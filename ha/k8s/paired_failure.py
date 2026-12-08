#!/usr/bin/env python3
"""Inject AMF/SMF owner failures concurrently behind a common preflight barrier."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import integrated
import takeover as t


def measure(result):
    t.snapshot(2)
    owners = {nf: integrated.owner(nf) for nf in ("amf", "smf")}
    barrier = threading.Barrier(2)

    def phase(nf):
        try:
            return t.phase(nf, owners[nf], ("ue", "ue2"), fault_barrier=barrier)
        except Exception:
            barrier.abort()
            raise

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {nf:executor.submit(phase, nf) for nf in owners}
        errors = []
        for nf, future in futures.items():
            try:
                result[nf] = future.result()
            except Exception as exc:
                result[nf] = {"passed":False, "error":str(exc)}
                errors.append(nf)
    if errors or not all(result[nf]["passed"] for nf in owners):
        raise RuntimeError("paired takeover failed; no further Session operations")
    windows = [result[nf]["fault_command_window"] for nf in owners]
    result["fault_command_span_ms"] = round((max(w[1] for w in windows) - min(w[0] for w in windows)) * 1000, 3)
    result["faults_within_one_second"] = result["fault_command_span_ms"] < 1000
    if not result["faults_within_one_second"]:
        raise RuntimeError("fault injection window too wide")
    result["release"] = t.release_check("ue2", 2)
    result["passed"] = result["release"]["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed":False, "scope":"concurrent AMF/SMF owner SIGKILL; two UEs; Pods, state, relay, UPF and DB survive"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result["scheduling"] = monitor.data
        result["passed"] = result["passed"] and monitor.data["max_sample_gap_ms"] < 1000
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
