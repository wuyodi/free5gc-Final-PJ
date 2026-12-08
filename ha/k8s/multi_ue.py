#!/usr/bin/env python3
"""Add a second synthetic UE, verify two-UE takeover, then release only UE2."""
import argparse
import copy
import json
from pathlib import Path
import shutil
import subprocess
import time
import takeover as t
import smf_allocations

UES = ("ue", "ue2")


def helm(*args):
    return subprocess.check_output([str(t.HERE / "tools/helm"), "--kubeconfig", str(t.HERE / "runtime/kubeconfig"), "-n", "free5gc-ha", *args], text=True)


def wait_pair(expected=2):
    for _ in range(100):
        try: return t.snapshot(expected)
        except (RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError): time.sleep(.2)
    raise RuntimeError(str(expected) + " UE checkpoints did not settle")


def subscriber(number):
    if not 2 <= number <= 16:
        raise ValueError('lab supports synthetic UE indices 2 through 16')
    digits = str(35693803564379 + number)
    total = sum(sum(map(int, str(int(digit) * (2 if index % 2 else 1)))) for index, digit in enumerate(digits))
    return ('imsi-' + str(208930000000000 + number), digits + str((-total) % 10), str(4370816125816150 + number))


def add_ue(payload, number=2, preflight=None):
    identity, imei, imeisv = subscriber(number)
    name = 'ue' + str(number)
    _, before = (preflight or t.snapshot)(number - 1)
    values = json.loads(helm("get", "values", "free5gc-ha", "-o", "json"))
    if name in values["workloads"]:
        raise RuntimeError(name.upper() + " already deployed; no changes made")
    expected = {'ue'} | {'ue' + str(i) for i in range(2, number)}
    deployed = {key for key in values['workloads'] if key == 'ue' or key.startswith('ue') and key[2:].isdigit()}
    if deployed != expected or '10.204.0.' + str(50 + number) in values['networks'].values():
        raise RuntimeError('unexpected UE topology or occupied address; no changes made')
    payload.mkdir(mode=0o700)
    spec = copy.deepcopy(values["workloads"]["ue"])
    mount = next(m for m in spec["containers"][0]["volumeMounts"] if m["mountPath"] == "/config/ue.yaml")
    volume = next(v for v in spec["volumes"] if v["name"] == mount["name"])
    config = subprocess.check_output(["docker", "exec", "cndifp-ha-control-plane", "cat", volume["hostPath"]["path"]], text=True)
    if config.count("imsi-208930000000001") != 1:
        raise RuntimeError("unexpected baseline UE identity")
    if config.count('356938035643809') != 1 or config.count('4370816125816151') != 1:
        raise RuntimeError('unexpected baseline device identity; no cluster changes made')
    (payload / (name + '.yaml')).write_text(config.replace("imsi-208930000000001", identity).replace("356938035643809", imei).replace("4370816125816151", imeisv))
    shutil.copytree(t.HERE.parent / "lab/fixtures", payload / "fixtures")
    fixture = payload / "fixtures/webconsole-subscription-data-reg-pdu-charging-offline.json"
    data = json.loads(fixture.read_text())
    if data["ueId"] != "imsi-208930000000001":
        raise RuntimeError("unexpected subscriber fixture")
    data["ueId"] = identity
    fixture.write_text(json.dumps(data))
    nodepath = "/opt/cndifp/releases/" + payload.name
    subprocess.run(["docker", "exec", "cndifp-ha-control-plane", "test", "!", "-e", nodepath], check=True)
    subprocess.run(["docker", "cp", str(payload), "cndifp-ha-control-plane:" + nodepath], check=True)
    job_spec = json.loads(t.run("get", "job", "seed", "-o", "json"))["spec"]["template"]["spec"]
    job_spec["volumes"] = [{"name": "fixtures", "hostPath": {"path": nodepath + "/fixtures", "type": "Directory"}}]
    job_name = 'seed-ue2' if number == 2 else 'seed-' + payload.name
    job = {"apiVersion":"batch/v1", "kind":"Job", "metadata":{"name":job_name, "namespace":"free5gc-ha"},
           "spec":{"backoffLimit":2,"template":{"spec":job_spec}}}
    job_path = payload / "seed.json"
    job_path.write_text(json.dumps(job))
    t.run("create", "-f", str(job_path))
    t.run("wait", "--for=condition=complete", "job/" + job_name, "--timeout=50s")
    volume["hostPath"]["path"] = nodepath + '/' + name + '.yaml'
    values["workloads"][name] = spec
    values["networks"][name] = "10.204.0." + str(50 + number)
    path = payload / "values.json"
    path.write_text(json.dumps(values, indent=2))
    helm("upgrade", "free5gc-ha", str(t.HERE / "chart"), "-f", str(path))
    _, after = wait_pair(number)
    original = [s for s in after["Sessions"] if s["Fields"]["Identifier"] != identity]
    if t.smf.session_identity(before) != t.smf.session_identity({"Sessions":original}):
        raise RuntimeError("adding UE changed an existing session identity")


def measure(result, payload, active):
    add_ue(payload)
    _, cp = wait_pair()
    resources = [smf_allocations.resource_sets(s) for s in cp["Sessions"]]
    result["distinct_resources"] = {k: resources[0][k].isdisjoint(resources[1][k]) for k in resources[0]}
    if not all(result["distinct_resources"].values()):
        raise RuntimeError("resource collision; no fault injected")
    for nf in ("amf", "smf"):
        result[nf] = t.phase(nf, active[nf] if isinstance(active, dict) else active, UES)
        if not result[nf]["passed"]:
            raise RuntimeError(nf + " takeover failed; remaining faults not injected")
    result["ue2_release"] = t.release_check("ue2", 2)
    result["final_ping"] = {ue: "5 packets transmitted, 5 received" in t.run("exec", ue + "-0", "--", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.204.0.1") for ue in UES}
    result["passed"] = result["ue2_release"]["passed"] and all(result["final_ping"].values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--active", choices=("active","backup"), default="active")
    args=parser.parse_args()
    result={"passed":False,"scope":"single Kubernetes node, two UEs, sequential AMF/SMF container SIGKILL and UE2 release"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result,args.payload.resolve(),args.active)
            except Exception as exc:result.update(passed=False,error=str(exc))
        result["scheduling"]=monitor.data
        result["passed"]=result["passed"] and monitor.data["max_sample_gap_ms"]<1000
        json.dump(result,out,indent=2);out.write("\n")
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["passed"] else 1)
