#!/usr/bin/env python3
"""Measure SMF restart without state restoration; never label restart as HA success."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import time

import amf_takeover as takeover
from amf_takeover import fault

fault.COMPOSE += ["-f", str(fault.LAB / "amf-release.yaml")]


def context_missing(log):
    return bool(re.search(r"SMContext\[[^]\r\n]+\] is not found", log))


def measure(result):
    run = fault.run
    initial = run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    before = takeover.checkpoint()
    if "3 packets transmitted, 3 received" not in initial or not before["Ready"] or len(before["UEs"]) != 1:
        raise RuntimeError("requires one healthy stable session; no fault injected")
    initial_ip = run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result["started_at"] = since
    logs = lambda service: run("logs", "--no-color", "--since", since, service)
    old_start = run("ps", "-q", "free5gc-smf").strip()
    inspect = lambda: subprocess.check_output(["docker", "inspect", "--format", "{{.State.StartedAt}}", old_start], text=True).strip()
    start_before = inspect()
    probe = subprocess.Popen(fault.COMPOSE + ["exec", "-T", "ue", "ping", "-D", "-n", "-c", "200", "-i", "0.1",
                              "-W", "2", "-I", "uesimtun0", "10.203.0.1"], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(1)
        result["fault_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        run("kill", "-s", "SIGKILL", "free5gc-smf")
        run("start", "free5gc-smf")
        result["smf_process_restarted"] = inspect() != start_before
        ping, _ = probe.communicate(timeout=50)
    finally:
        if probe.poll() is None:
            probe.kill()
            probe.communicate()
    match = re.search(r"(\d+) packets transmitted, (\d+) received", ping)
    result.update(ping_transmitted=int(match[1]) if match else 0, ping_received=int(match[2]) if match else 0)
    result.update(fault.ping_metrics(ping))
    after = takeover.checkpoint()
    ue = logs("ue")
    result.update(ue_ip_unchanged=initial_ip == run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0"),
                  amf_session_reference_unchanged=takeover.session_refs(before) == takeover.session_refs(after),
                  nas_counts_unchanged=takeover.counts(before) == takeover.counts(after),
                  new_registration_attempts=ue.count("Sending Initial Registration"),
                  new_authentication_requests=ue.count("Authentication Request received"),
                  new_session_establishment_requests=ue.count("Sending PDU Session Establishment Request"),
                  radio_link_failures=ue.count("Radio link failure detected"))
    # A retained AMF reference alone is insufficient: ask SMF to operate on it.
    run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 1")
    for _ in range(30):
        smf = logs("free5gc-smf")
        if context_missing(smf) or "PDU Session Release Command received" in logs("ue"):
            break
        time.sleep(.2)
    result["smf_context_not_found"] = context_missing(logs("free5gc-smf"))
    result["ue_received_release"] = "PDU Session Release Command received" in logs("ue")
    result["completed"] = True
    result["service_continuity_passed"] = (result["smf_process_restarted"] and result["ping_received"] == 200
         and result["ue_ip_unchanged"] and result["ue_received_release"] and not result["smf_context_not_found"]
         and not any(result[k] for k in ("new_registration_attempts", "new_authentication_requests",
                                        "new_session_establishment_requests", "radio_link_failures")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("preserve previous results; choose another output path")
    result = {"completed": False, "service_continuity_passed": False,
              "scope": "single VM; original SMF SIGKILL/restart without context restore; deliberate UE release after traffic probe"}
    with fault.SchedulingMonitor() as monitor:
        try:
            measure(result)
        except Exception as exc:
            result["error"] = str(exc)
    result["scheduling"] = monitor.data
    result["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
    result["passed"] = result["service_continuity_passed"] and not result["environment_stall_observed"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
