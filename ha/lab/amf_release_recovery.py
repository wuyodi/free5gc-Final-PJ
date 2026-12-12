#!/usr/bin/env python3
"""Recover an authenticated release while the original AMF waits for SMF."""
import argparse
import datetime
import json
import time

import amf_takeover as takeover
from amf_takeover import fault

fault.COMPOSE += ["-f", str(fault.LAB / "amf-release.yaml")]


def marker():
    return fault.run("exec", "-T", "amf-endpoint", "sh", "-c", "cat /ha/dirty 2>/dev/null || true").strip()


def wait_for(probe, description, seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(0.1)
    raise RuntimeError("timed out: " + description)


def measure(lost_reply=False):
    ping = fault.run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    if "3 packets transmitted, 3 received" not in ping:
        raise RuntimeError("baseline ping failed; no fault injected")
    wait_for(lambda: takeover.checkpoint()["Ready"] and not marker(), "stable checkpoint")
    before = takeover.checkpoint()
    standby_log = fault.run("logs", "--no-color", "free5gc-amf-backup")
    if "HA owner acquired" in standby_log:
        raise RuntimeError("requires fresh ha.sh reset release; no fault injected")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    logs = lambda service: fault.run("logs", "--no-color", "--since", since, service)
    processed_before_fault = False
    withheld_before_fault = False
    paused = False
    if not lost_reply:
        fault.run("pause", "free5gc-smf")
        paused = True
    try:
        fault.run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 1")
        wait_for(lambda: marker().startswith("release:"), "durable pending release")
        pending = takeover.checkpoint()
        if lost_reply:
            wait_for(lambda: "HA TEST: first release response cached; withholding reply" in logs("free5gc-smf"),
                     "SMF completed release and withheld its successful cached response")
            processed_before_fault = logs("free5gc-smf").count("Handle Pdu Session Release Request") == 1
            withheld_before_fault = "PDU Session Release Command received" not in logs("ue")
            if not processed_before_fault or not withheld_before_fault:
                raise RuntimeError("fault boundary was not reached; AMF not killed")
            # Freeze only AFTER SMF commits its result, so the restored journal can be inspected before retry returns.
            fault.run("pause", "free5gc-smf")
            paused = True
            if marker() != "release:" + pending["PendingRelease"]["ID"]:
                raise RuntimeError("another event revoked recovery window; AMF not killed")
        fault.run("kill", "-s", "SIGKILL", "free5gc-amf")
        wait_for(lambda: "HA restored UE bindings" in logs("free5gc-amf-backup"), "standby RAN binding")
        wait_for(lambda: marker().startswith("release:"), "standby reopened same operation")
        resumed = takeover.checkpoint()
    finally:
        if paused:
            fault.run("unpause", "free5gc-smf")
    wait_for(lambda: "HA pending release resumed" in logs("free5gc-amf-backup"), "release continuation")
    wait_for(lambda: "PDU Session Release Command received" in logs("ue"), "UE accepted release")
    wait_for(lambda: "Release SmContext[1]" in logs("free5gc-amf-backup"), "old session context released after N1/N2 completion")
    wait_for(lambda: "Sending PDU Session Establishment Request" in logs("ue"), "UE starts its normal replacement session")
    if lost_reply:
        wait_for(lambda: "HA TEST: original release caller disconnected before reply" in logs("free5gc-smf"),
                 "original HTTP caller disconnected")
    ue, smf, gnb = logs("ue"), logs("free5gc-smf"), logs("gnb")
    result = {
        "started_at": since,
        "scenario": ("AMF SIGKILL after SMF completed release but before its reply reached AMF"
                     if lost_reply else "AMF SIGKILL while SMF paused during UE-initiated session release"),
        "same_operation_id": pending["PendingRelease"]["ID"] == resumed["PendingRelease"]["ID"],
        "accepted_uplink_count_preserved": takeover.counts(pending) == takeover.counts(resumed),
        "uplink_accepted_before_fault": list(takeover.counts(pending).values())[0][0] > list(takeover.counts(before).values())[0][0],
        "smf_release_executions": smf.count("Handle Pdu Session Release Request"),
        "smf_cached_reply_hits": smf.count("HA release replay cache hit"),
        "new_registration_attempts": ue.count("Sending Initial Registration"),
        "new_authentication_requests": ue.count("Authentication Request received"),
        "gnb_sctp_connections": gnb.count("SCTP connection established"),
        "old_session_context_removed": "Release SmContext[1]" in logs("free5gc-amf-backup"),
        "ue_received_release": "PDU Session Release Command received" in ue,
        "scope": "release SMF-wait interval only; SMF process remains alive; intentional release permits new session/IP",
    }
    result["passed"] = (result["same_operation_id"] and result["accepted_uplink_count_preserved"]
        and result["uplink_accepted_before_fault"] and result["smf_release_executions"] == 1
        and result["smf_cached_reply_hits"] >= 1 and result["old_session_context_removed"]
        and result["ue_received_release"] and not result["new_registration_attempts"]
        and not result["new_authentication_requests"] and not result["gnb_sctp_connections"])
    if lost_reply:
        result.update(smf_completed_before_fault=processed_before_fault,
                      original_reply_withheld=withheld_before_fault,
                      original_caller_disconnected="HA TEST: original release caller disconnected before reply" in smf,
                      reply_gate_timed_out="HA TEST: release reply gate timed out" in smf)
        result["passed"] = (result["passed"] and processed_before_fault and withheld_before_fault
                            and result["original_caller_disconnected"] and not result["reply_gate_timed_out"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lost-reply", action="store_true", help="requires ha.sh reset reply-loss and fault-injection SMF build")
    args = parser.parse_args()
    if args.lost_reply:
        fault.COMPOSE += ["-f", str(fault.LAB / "smf-reply-loss.yaml")]
    with fault.SchedulingMonitor() as monitor:
        result = measure(args.lost_reply)
    result["scheduling"] = monitor.data
    result["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
    result["passed"] = result["passed"] and not result["environment_stall_observed"]
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
