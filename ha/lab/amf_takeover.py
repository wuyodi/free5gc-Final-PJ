#!/usr/bin/env python3
"""Crash active AMF, verify a different process resumes the existing UE."""
import argparse
import datetime
import json
import subprocess
import time

import amf_fault as fault

fault.COMPOSE += ["-f", str(fault.LAB / "amf-ha.yaml")]


def checkpoint():
    return json.loads(fault.run("exec", "-T", "amf-endpoint", "cat", "/ha/checkpoint.json"))


def counts(cp):
    return {ue["Data"]["Supi"]: [ue["ULCount"], ue["DLCount"]] for ue in (cp.get("UEs") or [])}


def measure(control=False, packets=100):
    with fault.SchedulingMonitor() as monitor:
        result = _measure(control, packets)
    result["diagnostic_version"] = 2
    result["scheduling"] = monitor.data
    result["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
    # Do not certify a stability run during a VM-wide scheduling interruption.
    result["passed"] = result["passed"] and not result["environment_stall_observed"]
    return result


def session_refs(cp):
    return {ue["Data"]["Supi"]: ue["Sessions"] for ue in (cp.get("UEs") or [])}


def _measure(control=False, packets=100):
    initial = fault.run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2",
                       "-I", "uesimtun0", "10.203.0.1")
    if "3 packets transmitted, 3 received" not in initial:
        raise RuntimeError("baseline ping failed; no fault injected")
    for _ in range(30):
        before = checkpoint()
        if before["Ready"] and len(before["UEs"]) == 1:
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("requires one settled UE checkpoint; run ha.sh reset")
    initial_ip = fault.run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0")
    backup_log = fault.run("logs", "--no-color", "free5gc-amf-backup")
    if "HA waiting for local ownership" not in backup_log or "HA owner acquired" in backup_log:
        raise RuntimeError("backup must be waiting; run ha.sh reset")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    fault_at = None
    rebound_checkpoint = None
    probe = subprocess.Popen(fault.COMPOSE + ["exec", "-T", "ue", "ping", "-D", "-n", "-c", str(packets),
                              "-i", "0.1", "-W", "2", "-I", "uesimtun0", "10.203.0.1"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(0.5)
        takeover, observed_ms = False, None
        if not control:
            fault_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
            started = time.monotonic()
            fault.run("kill", "-s", "SIGKILL", "free5gc-amf")
            for _ in range(60):
                log = fault.run("logs", "--no-color", "--since", since, "free5gc-amf-backup")
                if "HA restored UE bindings" in log:
                    takeover = True
                    rebound_checkpoint = checkpoint()
                    break
                time.sleep(0.1)
            observed_ms = round((time.monotonic() - started) * 1000)
        ping, _ = probe.communicate(timeout=packets // 10 + 25)
    finally:
        if probe.poll() is None:
            probe.kill()
            probe.communicate()
    probe_completed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    after = checkpoint()
    same_ip = initial_ip == fault.run("exec", "-T", "ue", "ip", "-4", "addr", "show", "dev", "uesimtun0")
    ue_before_release = fault.run("logs", "--no-color", "--since", since, "ue")
    # The former active must become a waiter while backup continues to own the endpoint.
    restart_since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if not control:
        fault.run("start", "free5gc-amf")
    waiting = False
    for _ in range(30):
        old_log = fault.run("logs", "--no-color", "--since", restart_since, "free5gc-amf")
        if control:
            waiting = "HA owner acquired" not in fault.run("logs", "--no-color", "free5gc-amf-backup")
            break
        if "HA waiting for local ownership" in old_log:
            waiting = "HA owner acquired" not in old_log
            break
        time.sleep(0.1)
    fault.run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 1")
    for _ in range(20):
        time.sleep(1)
        ue = fault.run("logs", "--no-color", "--since", since, "ue")
        if "PDU Session Release Command received" in ue:
            break
    result = fault.summarize(ping, ue_before_release,
                            fault.run("logs", "--no-color", "--since", since, "gnb"),
                            fault.run("logs", "--no-color", "--since", since, "n2relay"),
                            fault.run("logs", "--no-color", "--since", since, "free5gc-smf"),
                            release_ue=ue)
    result.update(started_at=since, backup_rebound_existing_ue=takeover, ue_ip_unchanged=same_ip,
                  nas_counts_unchanged_at_takeover=(counts(before) == counts(rebound_checkpoint) if rebound_checkpoint else None),
                  nas_counts_unchanged_at_probe_end=counts(before) == counts(after),
                  status_subscriptions_preserved=before["StatusSubscriptions"] == after["StatusSubscriptions"],
                  session_references_preserved=session_refs(before) == session_refs(after),
                  previous_active_waiting=waiting, observed_rebind_ms=observed_ms,
                  scope="single VM; stable PDU session; matched control/SIGKILL probe; polling and reply gaps are not outage latency")
    result.update(mode="control" if control else "failover", fault_at=fault_at,
                  radio_link_failures=ue_before_release.count("Radio link failure detected"),
                  signal_losses=ue_before_release.count("Signal lost for cell"),
                  service_requests=ue_before_release.count("Sending Service Request"))
    result["radio_events"] = [line for line in ue_before_release.splitlines()
                              if any(text in line for text in ("Signal lost for cell", "Radio link failure", "Sending Service Request", "Service Accept"))]
    result["post_probe_radio_link_failures"] = max(0, ue.count("Radio link failure detected") - result["radio_link_failures"])
    result["post_probe_registration_attempts"] = max(0, ue.count("Sending Initial Registration") - result["new_registration_attempts"])
    result["post_probe_authentication_requests"] = max(0, ue.count("Authentication Request received") - result["new_authentication_requests"])
    result["probe_completed_at"] = probe_completed_at
    result["release_radio_events"] = [line for line in ue.splitlines()
                                      if any(text in line for text in ("Signal lost for cell", "Radio link failure", "Sending Service Request", "Service Accept", "Release Request", "Release Command"))]
    result.update(fault.ping_metrics(ping))
    # Both arms have identical traffic and control-plane requirements; only the fault differs.
    result["passed"] = (result["ping_transmitted"] == packets and result["ping_received"] == packets
                        and result["session_release_completed"] and same_ip and waiting
                        and result["status_subscriptions_preserved"] and result["session_references_preserved"]
                        and not any(result[k] for k in ("new_registration_attempts", "new_authentication_requests",
                            "new_session_establishment_requests", "gnb_sctp_connections", "radio_link_failures", "signal_losses",
                            "post_probe_radio_link_failures", "post_probe_registration_attempts", "post_probe_authentication_requests"))
                        and result["nas_counts_unchanged_at_probe_end"]
                        and (control or (takeover and result["relay_backend_reconnected"]
                                         and result["nas_counts_unchanged_at_takeover"])))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", action="store_true", help="same probe without killing AMF")
    parser.add_argument("--packets", type=int, default=100)
    args = parser.parse_args()
    if not 10 <= args.packets <= 600:
        parser.error("packets must be between 10 and 600")
    result = measure(args.control, args.packets)
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
