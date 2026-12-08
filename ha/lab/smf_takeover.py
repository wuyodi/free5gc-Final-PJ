#!/usr/bin/env python3
"""Kill active SMF; verify a waiting backup uses the existing session and UPF association."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import time

import amf_takeover as amf
from amf_takeover import fault

COMPOSE = fault.COMPOSE + ["-f", str(fault.LAB / "amf-release.yaml"), "-f", str(fault.LAB / "smf-ha.yaml")]


def run(*args):
    return subprocess.check_output(COMPOSE + list(args), text=True, stderr=subprocess.STDOUT, timeout=60)


def smf_checkpoint(service):
    run("exec", "-T", service, "sh", "-c", "test ! -e /ha-smf/dirty")
    return json.loads(run("exec", "-T", service, "cat", "/ha-smf/checkpoint.json"))["Payload"]


def session_identity(checkpoint):
    fields = ("Ref", "Identifier", "PDUSessionID", "PDUAddress", "LocalULTeid", "LocalDLTeid",
              "LocalULTeidForSplitPDUSession", "LocalDLTeidForSplitPDUSession", "PFCPContext",
              "ChargingID", "ChargingDataRef")
    return sorted((json.dumps({k: s["Fields"][k] for k in fields}, sort_keys=True)
                   for s in checkpoint.get("Sessions") or []))


def measure(result, victim):
    survivor = "free5gc-smf-backup" if victim == "free5gc-smf" else "free5gc-smf"
    ping = run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    if "3 packets transmitted, 3 received" not in ping:
        raise RuntimeError("baseline ping failed; no fault injected")
    before = smf_checkpoint(victim)
    amf_before = amf.checkpoint()
    if len(before.get("Sessions") or []) != 1 or len(amf_before.get("UEs") or []) != 1:
        raise RuntimeError("requires one stable saved session; no fault injected")
    # AMF is not failed in this experiment. Its own takeover eligibility can
    # remain false after a multi-session procedure even while SMF is settled.
    result["amf_checkpoint_ready_before"] = amf_before["Ready"]
    survivor_id = run("ps", "--all", "-q", survivor).strip()
    survivor_started = subprocess.check_output(["docker", "inspect", "--format", "{{.State.StartedAt}}", survivor_id], text=True).strip()
    logs = run("logs", "--no-color", "--since", survivor_started, survivor)
    if "SMF HA backup waiting for local owner" not in logs or "SMF HA owner ready" in logs:
        raise RuntimeError("survivor must be a fresh waiting backup; no fault injected")
    initial_ip = run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result.update(started_at=since, victim=victim, survivor=survivor)
    probe = subprocess.Popen(COMPOSE + ["exec", "-T", "ue", "ping", "-D", "-n", "-c", "300", "-i", "0.1",
                                       "-W", "2", "-I", "uesimtun0", "10.203.0.1"],
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        time.sleep(1)
        result["fault_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        run("kill", "-s", "SIGKILL", victim)
        ping, _ = probe.communicate(timeout=50)
    finally:
        if probe.poll() is None:
            probe.kill()
            probe.communicate()
    match = re.search(r"(\d+) packets transmitted, (\d+) received", ping)
    result.update(ping_transmitted=int(match[1]) if match else 0, ping_received=int(match[2]) if match else 0)
    result.update(fault.ping_metrics(ping))
    log = lambda service: run("logs", "--no-color", "--since", since, service)
    backup_log = log(survivor)
    result["backup_restored"] = "SMF HA owner ready: restored sessions=1" in backup_log
    result["association_resumed"] = "SMF HA resumed existing PFCP association" in backup_log
    result["new_association_setup"] = "Sending PFCP Association Request" in backup_log
    result["original_process_stopped"] = victim not in run("ps", "--status", "running", "--services").splitlines()
    if not result["backup_restored"] or not result["association_resumed"]:
        raise RuntimeError("backup did not restore existing session and association")
    after = smf_checkpoint(survivor)
    result["smf_session_preserved"] = session_identity(before) == session_identity(after)
    amf_after = amf.checkpoint()
    result["amf_session_reference_unchanged"] = amf.session_refs(amf_before) == amf.session_refs(amf_after)
    result["nas_counts_unchanged"] = amf.counts(amf_before) == amf.counts(amf_after)
    result["ue_ip_unchanged"] = initial_ip == run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0")
    ue = log("ue")
    result.update(new_registration_attempts=ue.count("Sending Initial Registration"),
                  new_authentication_requests=ue.count("Authentication Request received"),
                  new_session_establishment_requests=ue.count("Sending PDU Session Establishment Request"),
                  radio_link_failures=ue.count("Radio link failure detected"))
    run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 1")
    for _ in range(50):
        ue = log("ue")
        if "PDU Session Release Command received" in ue and "PDU Session establishment is successful" in ue:
            break
        time.sleep(.2)
    result["original_session_released"] = "PDU Session Release Command received" in ue
    result["replacement_session_established"] = "PDU Session establishment is successful" in ue
    result["smf_context_not_found"] = bool(re.search(r"SMContext\[[^]\r\n]+\] is not found", log(survivor)))
    result["charging_release_completed"] = "Send Charging Data Request[Termination] successfully" in log(survivor)
    result["charging_http_errors"] = sum(1 for line in log("free5gc-chf").splitlines()
                                         if "/chargingdata" in line and re.search(r"\|\s*[45]\d\d\s*\|", line))
    result["replacement_ping"] = "5 packets transmitted, 5 received" in run(
        "exec", "-T", "ue", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    result["functional_checks_passed"] = (result["ping_received"] == 300 and result["reply_window_bounded"]
        and all(result[k] for k in ("original_process_stopped", "backup_restored", "association_resumed",
            "smf_session_preserved", "amf_session_reference_unchanged", "nas_counts_unchanged", "ue_ip_unchanged",
            "original_session_released", "replacement_session_established", "replacement_ping", "charging_release_completed"))
        and not any(result[k] for k in ("new_association_setup", "new_registration_attempts", "new_authentication_requests",
            "new_session_establishment_requests", "radio_link_failures", "smf_context_not_found", "charging_http_errors")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--victim", choices=("free5gc-smf", "free5gc-smf-backup"), default="free5gc-smf")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("preserve previous evidence; choose a new output path")
    result = {"passed": False, "functional_checks_passed": False,
              "scope": "single VM; stable active IPv4 session; SMF SIGKILL and waiting backup; UPF stays alive; intentional release after continuity probe"}
    with fault.SchedulingMonitor() as monitor:
        try:
            measure(result, args.victim)
        except Exception as exc:
            result["error"] = str(exc)
    result["scheduling"] = monitor.data
    result["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
    result["passed"] = result["functional_checks_passed"] and not result["environment_stall_observed"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
