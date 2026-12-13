#!/usr/bin/env python3
"""Run sequential cross-NF acceptance on one settled, single-UE Kubernetes lab."""
import argparse
import signal
import importlib.util
import json
from pathlib import Path
import takeover as t

# Compose has scripts with the same names; load this directory explicitly.
def local_module(name):
    spec = importlib.util.spec_from_file_location("k8s_integrated_" + name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


upf_recovery = local_module("upf_recovery")
db_failover = local_module("db_failover")
multi_ue = local_module("multi_ue")
upf_scale = local_module("upf_scale")


from ha_ownership import owner


def measure(result, payload):
    t.snapshot()
    workloads = json.loads(multi_ue.helm("get", "values", "free5gc-ha", "-o", "json"))["workloads"]
    if "ue2" in workloads:
        raise RuntimeError("requires one UE without an existing UE2 workload")
    if [c['name'] for c in workloads.get('relay', {}).get('containers', [])] != ['active', 'backup']:
        raise RuntimeError('requires the default two-slot relay before any fault injection')
    payload.mkdir(mode=0o700)

    def stage(name, action):
        print("Starting " + name, flush=True)
        data = result.setdefault("stages", {}).setdefault(name, {"passed": False})
        action(data)
        if not data["passed"]:
            raise RuntimeError(name + " failed; remaining faults not injected")
        print("Passed " + name, flush=True)

    stage("upf", upf_recovery.measure)
    for nf in ("amf", "smf"):
        stage(nf, lambda data: data.update(t.phase(nf, owner(nf))))
    stage("release", lambda data: data.update(t.release_check()))
    stage("db", db_failover.measure)
    stage("multi_ue", lambda data: multi_ue.measure(data, payload / (payload.name + "-ue2"), {nf: owner(nf) for nf in ("amf", "smf")}))
    stage("scale", lambda data: upf_scale.measure(data, payload / (payload.name + "-scale"), owner("smf")))
    stage("relay", local_module("relay_takeover").measure)
    stage("relay_reverse", local_module("relay_takeover").measure)
    stage("relay_amf_backend", local_module("relay_backend").measure)
    t.snapshot(2)
    result["passed"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    def interrupt(*_):
        raise InterruptedError("Integration interrupted")
    signal.signal(signal.SIGTERM, interrupt)
    result = {"passed": False, "scope": "single node; sequential faults in the same environment; deliberate session replacements during drain"}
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
