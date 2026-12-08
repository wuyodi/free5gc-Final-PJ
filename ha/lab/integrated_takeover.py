#!/usr/bin/env python3
"""Verify UPF restoration, AMF/SMF takeover and replica failover in one lab topology."""
import argparse
import json
from pathlib import Path

import upf_recovery as upf
import core_takeover as core
import db_failover as database


def measure(result):
    compose = ["docker", "compose"]
    for name in ("compose", "n2-relay", "amf-ha", "amf-release", "upf-restoration", "smf-ha", "db-replica", "integrated"):
        compose += ["-f", str(core.smf.fault.LAB / (name + ".yaml"))]
    core.smf.COMPOSE = compose
    core.smf.fault.COMPOSE = compose
    database.COMPOSE = compose
    database.replica.COMPOSE = compose
    for name, measure_stage in (("upf", upf.measure), ("core", core.measure), ("database", database.measure)):
        print("Starting stage: " + name, flush=True)
        result[name] = {"passed": False}
        if name == "core":
            core.allocations.wait_sessions("free5gc-smf", 1)
        measure_stage(result[name])
        if not result[name]["passed"]:
            raise RuntimeError(name + " stage failed; remaining faults not injected")
        print("Passed stage: " + name, flush=True)
    result["passed"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = {"passed": False, "scope": "single VM; UPF restart restoration, sequential AMF/SMF takeover, then Mongo primary failure; intentional fresh UE during DB test"}
    with args.output.open("x") as out:
        with core.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result["scheduling"] = monitor.data
        result["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
        result["passed"] = result["passed"] and not result["environment_stall_observed"]
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
