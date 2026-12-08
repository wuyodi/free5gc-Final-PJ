#!/usr/bin/env python3
"""Verify fail-closed behavior; this test does NOT demonstrate service recovery."""
import argparse
import datetime
import json
import subprocess
import time

import amf_takeover as takeover
from amf_takeover import fault


def dirty():
    return subprocess.run(fault.COMPOSE + ["exec", "-T", "amf-endpoint", "test", "-f", "/ha/dirty"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode == 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--active", choices=["free5gc-amf", "free5gc-amf-backup"], default="free5gc-amf")
    args = parser.parse_args()
    standby = "free5gc-amf" if args.active.endswith("-backup") else "free5gc-amf-backup"
    ping = fault.run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2",
                     "-I", "uesimtun0", "10.203.0.1")
    if "3 packets transmitted, 3 received" not in ping:
        raise RuntimeError("baseline failed; no fault injected")
    for _ in range(30):
        if takeover.checkpoint()["Ready"] and not dirty():
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("checkpoint not settled; no fault injected")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    fault.run("pause", "free5gc-smf")
    try:
        fault.run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 1")
        for _ in range(50):
            if dirty():
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("no interrupted transaction observed; AMF not killed")
        fault.run("kill", "-s", "SIGKILL", args.active)
    finally:
        fault.run("unpause", "free5gc-smf")
    for _ in range(50):
        log = fault.run("logs", "--no-color", "--since", since, standby)
        if "HA startup refused" in log:
            break
        time.sleep(0.1)
    refused = "HA transaction was interrupted; refusing stale state" in log
    result = {
        "started_at": since, "active_killed": args.active, "standby": standby,
        "dirty_marker_retained": dirty(), "stale_state_refused": refused,
        "standby_became_owner": "HA owner acquired" in log,
        "continuity_restored": False,
        "scope": "fail-closed safety test; operator reset required, not seamless in-flight failover",
    }
    result["safety_test_passed"] = refused and result["dirty_marker_retained"] and not result["standby_became_owner"]
    print(json.dumps(result, indent=2))
    return 0 if result["safety_test_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
