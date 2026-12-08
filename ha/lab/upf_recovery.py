#!/usr/bin/env python3
"""Crash UPF and verify existing UE/session recovery, then exercise session release."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import time

import amf_takeover as takeover
from amf_takeover import fault

fault.COMPOSE += ["-f", str(fault.LAB / "amf-release.yaml"), "-f", str(fault.LAB / "upf-restoration.yaml")]


def measure(result):
    run = fault.run
    initial = run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    before = takeover.checkpoint()
    if "3 packets transmitted, 3 received" not in initial or not before["Ready"] or len(before["UEs"]) != 1:
        raise RuntimeError("requires one healthy stable UE; no fault injected")
    initial_ip = run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    logs = lambda service: run("logs", "--no-color", "--since", since, service)
    result["started_at"] = since
    probe = subprocess.Popen(fault.COMPOSE + ["exec", "-T", "ue", "ping", "-D", "-n", "-c", "300",
                             "-i", "0.1", "-W", "2", "-I", "uesimtun0", "10.203.0.1"],
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        time.sleep(1)
        result["fault_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        old_start = subprocess.check_output(["docker", "inspect", "--format", "{{.State.StartedAt}}", "cndifp-ha-free5gc-upf-1"], text=True).strip()
        run("kill", "-s", "SIGKILL", "free5gc-upf")
        run("start", "free5gc-upf")
        new_start = subprocess.check_output(["docker", "inspect", "--format", "{{.State.StartedAt}}", "cndifp-ha-free5gc-upf-1"], text=True).strip()
        result["upf_process_restarted"] = old_start != new_start
        if not result["upf_process_restarted"]:
            raise RuntimeError("UPF process did not restart")
        ping, _ = probe.communicate(timeout=60)
    finally:
        if probe.poll() is None:
            probe.kill()
            probe.communicate()
    counts = re.search(r"(\d+) packets transmitted, (\d+) received", ping)
    result.update(ping_transmitted=int(counts[1]) if counts else 0, ping_received=int(counts[2]) if counts else 0)
    result.update(fault.ping_metrics(ping))
    after = takeover.checkpoint()
    ue = logs("ue")
    result.update(ue_ip_unchanged=initial_ip == run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0"),
                  session_references_preserved=takeover.session_refs(before) == takeover.session_refs(after),
                  nas_counts_unchanged=takeover.counts(before) == takeover.counts(after),
                  new_registration_attempts=ue.count("Sending Initial Registration"),
                  new_authentication_requests=ue.count("Authentication Request received"),
                  new_session_establishment_requests=ue.count("Sending PDU Session Establishment Request"),
                  radio_link_failures=ue.count("Radio link failure detected"),
                  gnb_sctp_connections=logs("gnb").count("SCTP connection established"),
                  upf_restoration_completed="HA UPF restoration completed: sessions=1" in logs("free5gc-smf"))
    post = run("exec", "-T", "ue", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    result["post_recovery_ping"] = "5 packets transmitted, 5 received" in post
    if result["upf_restoration_completed"] and result["post_recovery_ping"]:
        run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 1")
        for _ in range(30):
            if "Release SmContext[1]" in logs("free5gc-amf"):
                result["session_release_completed"] = "PDU Session Release Command received" in logs("ue")
                break
            time.sleep(.2)
    final_ue = logs("ue")
    result["radio_link_failures"] = final_ue.count("Radio link failure detected")
    result["new_registration_attempts"] = final_ue.count("Sending Initial Registration")
    result["new_authentication_requests"] = final_ue.count("Authentication Request received")
    result["gnb_sctp_connections"] = logs("gnb").count("SCTP connection established")
    result["functional_checks_passed"] = (result["upf_process_restarted"] and result["upf_restoration_completed"] and result["post_recovery_ping"]
        and result.get("session_release_completed", False) and result["ue_ip_unchanged"]
        and result["session_references_preserved"] and result["nas_counts_unchanged"]
        and not any(result[k] for k in ("new_registration_attempts", "new_authentication_requests",
                     "new_session_establishment_requests", "radio_link_failures", "gnb_sctp_connections")))
    # Report the proposal's target separately; ping reply gaps are only a sampled bound.
    result["sampled_reply_gap_below_1s"] = (result["reply_window_bounded"]
                                             and result["max_observed_reply_gap_ms"] is not None
                                             and result["max_observed_reply_gap_ms"] < 1000)
    result["passed"] = result["functional_checks_passed"] and result["sampled_reply_gap_below_1s"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("keep existing evidence; choose a new output path")
    result = {"passed": False, "scope": "UPF SIGKILL followed by explicit container start in one VM; SMF survives and restores stable sessions; offline usage gap is not recovered"}
    with fault.SchedulingMonitor() as monitor:
        try:
            measure(result)
        except Exception as exc:
            result.update(passed=False, error=str(exc))
    result["scheduling"] = monitor.data
    result["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
    result["passed"] = result["passed"] and not result["environment_stall_observed"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
