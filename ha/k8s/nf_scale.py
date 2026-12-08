#!/usr/bin/env python3
"""Reduce each HA pair to its backup slot, then restore pairs; same-node Pod replacements."""
import argparse
import copy
import json
from pathlib import Path
import integrated
import multi_ue
import pod_replace
import takeover as t


def measure(result, payload):
    t.snapshot(2)
    values = json.loads(multi_ue.helm("get", "values", "free5gc-ha", "-o", "json"))
    for nf in ("amf", "smf"):
        if {c["name"] for c in values["workloads"][nf]["containers"]} != {"active", "backup"}:
            raise RuntimeError("requires original HA pairs; no workload changed")
        integrated.owner(nf)
    original = copy.deepcopy(values)
    payload.mkdir(mode=0o700)
    path = payload / "values.json"
    for mode in ("reduce", "restore"):
        for nf in ("amf", "smf"):
            print(mode + " " + nf, flush=True)
            containers = original["workloads"][nf]["containers"]
            values["workloads"][nf]["containers"] = [c for c in containers if mode == "restore" or c["name"] == "backup"]
            path.write_text(json.dumps(values, indent=2))
            multi_ue.helm("upgrade", "free5gc-ha", str(t.HERE / "chart"), "--reset-values", "-f", str(path))
            step = result.setdefault(mode + "_" + nf, {"passed":False})
            pod_replace.phase(nf, step)
            info = t.pod(nf)
            expected = {"backup"} if mode == "reduce" else {"active", "backup"}
            step["desired_slots"] = {c["name"] for c in info["spec"]["containers"]} == expected
            step["running_slots"] = {c["name"] for c in info["status"]["containerStatuses"] if "running" in c["state"]} == expected
            step["owner"] = integrated.owner(nf)
            step["passed"] = step["passed"] and step["desired_slots"] and step["running_slots"]
            if not step["passed"]:
                raise RuntimeError(mode + " " + nf + " failed; remaining workloads unchanged")
            step["release"] = t.release_check("ue2", 2)
            if not step["release"]["passed"]:
                step["passed"] = False
                raise RuntimeError(mode + " " + nf + " control operation failed")
    result["passed"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed":False, "scope":"two to one container per NF, then restore pairs; no AMF/SMF load sharding; same node with surviving state, relay and UPF"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.payload.resolve())
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result["scheduling"] = monitor.data
        result["passed"] = result["passed"] and monitor.data["max_sample_gap_ms"] < 1000
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
