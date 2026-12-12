#!/usr/bin/env python3
"""Release a second session, then fail AMF and SMF in sequence on the single-VM lab."""
import argparse
import json
from pathlib import Path
import time

import smf_allocations as allocations
import smf_takeover as smf


def settled_amf():
    for _ in range(100):
        cp = smf.amf.checkpoint()
        if cp["Ready"] and len(cp.get("UEs") or []) == 1 and len(cp["UEs"][0]["Sessions"]) == 1:
            return True
        time.sleep(.2)
    return False


def measure(result):
    # All stages must operate on the same compose topology and live session history.
    smf.fault.COMPOSE = list(smf.COMPOSE)
    if not settled_amf():
        raise RuntimeError("AMF must be settled before the experiment; no fault injected")
    result["allocations"] = {}
    allocations.measure(result["allocations"], "free5gc-smf")
    result["amf_ready_after_second_release"] = settled_amf()
    if not result["allocations"]["passed"] or not result["amf_ready_after_second_release"]:
        raise RuntimeError("second-session release did not settle; no fault injected")
    result["amf_takeover"] = smf.amf.measure(packets=300)
    if not result["amf_takeover"]["passed"]:
        raise RuntimeError("AMF takeover failed; SMF fault not injected")
    allocations.wait_sessions("free5gc-smf", 1)
    if not settled_amf():
        raise RuntimeError("replacement session did not settle; SMF fault not injected")
    result["smf_takeover"] = {}
    with smf.fault.SchedulingMonitor() as monitor:
        smf.measure(result["smf_takeover"], "free5gc-smf")
    result["smf_takeover"]["scheduling"] = monitor.data
    result["smf_takeover"]["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
    result["smf_takeover"]["passed"] = (result["smf_takeover"]["functional_checks_passed"]
                                               and not result["smf_takeover"]["environment_stall_observed"])
    result["passed"] = result["smf_takeover"]["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed": False, "scope": "single VM; one UE; second-session release; sequential AMF then SMF SIGKILL; UPF and relay remain alive"}
    with args.output.open("x") as out:
        try:
            measure(result)
        except Exception as exc:
            result["error"] = str(exc)
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
