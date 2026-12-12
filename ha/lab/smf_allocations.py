#!/usr/bin/env python3
"""After SMF takeover, create a second live session and check resource ownership."""
import argparse
import json
from pathlib import Path
import subprocess
import time

import smf_takeover as takeover


def resource_sets(record):
    f = record["Fields"]
    pcs = list(f["PFCPContext"].values())
    return {
        "ip": {f["PDUAddress"]},
        "teid": {f[k] for k in ("LocalULTeid", "LocalDLTeid", "LocalULTeidForSplitPDUSession", "LocalDLTeidForSplitPDUSession")},
        "cp_seid": {p["LocalSEID"] for p in pcs},
        "up_seid": {p["RemoteSEID"] for p in pcs},
        "pdr": {int(i) for p in pcs for i in p["PDRs"]},
        "far": {r["FAR"]["FARID"] for p in pcs for r in p["PDRs"].values()},
        "qer": {q["QERID"] for p in pcs for r in p["PDRs"].values() for q in r.get("QER") or []},
        "charging_id": {f["ChargingID"]},
    }


def wait_sessions(service, count):
    for _ in range(100):
        try:
            cp = takeover.smf_checkpoint(service)
            if len(cp.get("Sessions") or []) == count:
                return cp
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            pass
        time.sleep(.2)
    raise RuntimeError("session count did not settle into a clean checkpoint")


def measure(result, service):
    run = takeover.run
    before = takeover.smf_checkpoint(service)
    if len(before.get("Sessions") or []) != 1:
        raise RuntimeError("requires one stable session; no additional session requested")
    original = before["Sessions"][0]
    if original["Fields"]["PDUSessionID"] != 1:
        raise RuntimeError("requires lab session 1; no additional session requested")
    try:
        run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e",
            "ps-establish IPv4 --sst 1 --sd 0x010203 --dnn internet")
        both = wait_sessions(service, 2)["Sessions"]
        by_id = {s["Fields"]["PDUSessionID"]: s for s in both}
        if set(by_id) != {1, 2}:
            raise RuntimeError("unexpected session IDs")
        resources = [resource_sets(by_id[i]) for i in (1, 2)]
        result["distinct_resources"] = {k: resources[0][k].isdisjoint(resources[1][k]) for k in resources[0]}
        result["original_identity_preserved"] = (takeover.session_identity({"Sessions": [original]}) ==
                                                  takeover.session_identity({"Sessions": [by_id[1]]}))
        result["both_session_ping"] = all("5 packets transmitted, 5 received" in run(
            "exec", "-T", "ue", "ping", "-n", "-c", "5", "-W", "2", "-I", interface, "10.203.0.1")
            for interface in ("uesimtun0", "uesimtun1"))
    finally:
        run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 2")
    remaining = wait_sessions(service, 1)
    result["original_remains_after_second_release"] = (takeover.session_identity(before) == takeover.session_identity(remaining))
    result["original_ping_after_second_release"] = "5 packets transmitted, 5 received" in run(
        "exec", "-T", "ue", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    result["passed"] = (all(result["distinct_resources"].values()) and result["original_identity_preserved"]
                        and result["both_session_ping"] and result["original_remains_after_second_release"]
                        and result["original_ping_after_second_release"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--service", choices=("free5gc-smf", "free5gc-smf-backup"), default="free5gc-smf-backup")
    args = p.parse_args()
    if args.output.exists():
        p.error("preserve previous evidence; choose a new output path")
    result = {"passed": False, "scope": "one UE; two simultaneous IPv4 sessions after SMF takeover; second session intentionally released"}
    try:
        measure(result, args.service)
    except Exception as exc:
        result["error"] = str(exc)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
