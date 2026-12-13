#!/usr/bin/env python3
"""Add UPF2, direct replacement sessions to it, safely remove UPF, and retain topology through SMF HA."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import time
from ha_ownership import owner, UPF_OWNER_STATE
import multi_ue as multi
import takeover as t


def settled_snapshot(expected=2):
    """Wait briefly for a clean checkpoint after removing a UPF."""
    deadline = time.monotonic() + 5
    while True:
        try:
            return t.snapshot(expected)
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 1 or exc.cmd[-3:] not in (
                    ['sh', '-c', 'test ! -e /ha/dirty'],
                    ['sh', '-c', 'test ! -e /ha-smf/dirty']):
                raise
        if time.monotonic() >= deadline:
            raise RuntimeError('checkpoint stayed dirty for 5 seconds after UPF removal')
        time.sleep(.2)


def api(method, path, data=None):
    command = ["docker", "exec", t.NODE, "curl", "-sS", "--max-time", "15",
               "-w", "\n%{http_code}", "-X", method, "-H", "Content-Type: application/json"]
    if data is not None:
        command += ["-d", json.dumps(data)]
    response = subprocess.check_output(command + ["http://10.204.0.2:8000/upi/v1" + path], text=True)
    body, code = response.rsplit("\n", 1)
    return {"status": int(code), "body": json.loads(body or "{}")}


def expect(response, code):
    if response["status"] != code:
        raise RuntimeError("unexpected UPI response: " + json.dumps(response))
    return response["body"]


def ping_pair():
    return {ue: "5 packets transmitted, 5 received" in t.run("exec", ue + "-0", "--", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.204.0.1") for ue in multi.UES}


def second_upf_spec(original):
    spec = copy.deepcopy(original)
    for volume in spec.get("volumes", []):
        if volume["name"] == "ha-lock":
            if volume["hostPath"]["path"] != "/opt/cndifp/state/upf":
                raise RuntimeError("unexpected UPF lock path; no topology changed")
            volume["hostPath"]["path"] = "/opt/cndifp/state/upf2"
    return spec


def measure(result, payload, active):
    _, before = t.snapshot(2)
    if set(before["UPFs"]) != {"UPF"} or any(s["SelectedUPF"] != "UPF" for s in before["Sessions"]):
        raise RuntimeError("requires two settled sessions on original UPF; no topology changed")
    values = json.loads(multi.helm("get", "values", "free5gc-ha", "-o", "json"))
    if "upf2" in values["workloads"] or "upf" not in values["workloads"]:
        raise RuntimeError("unexpected UPF workloads; no topology changed")
    if not all(ping_pair().values()):
        raise RuntimeError("baseline traffic failed; no topology changed")
    payload.mkdir(mode=0o700)
    spec = second_upf_spec(values["workloads"]["upf"])
    mount = next(m for m in spec["containers"][0]["volumeMounts"] if m["mountPath"] == "/free5gc/config/upfcfg.yaml")
    volume = next(v for v in spec["volumes"] if v["name"] == mount["name"])
    config = subprocess.check_output(["docker", "exec", t.NODE, "cat", volume["hostPath"]["path"]], text=True)
    (payload / "upf2.yaml").write_text(config.replace("upf.free5gc.org", "10.204.0.9").replace("10.60.", "10.62.").replace("10.61.", "10.63."))
    nodepath = "/opt/cndifp/releases/" + payload.name
    subprocess.run(["docker", "exec", t.NODE, "test", "!", "-e", nodepath], check=True)
    subprocess.run(["docker", "cp", str(payload), t.NODE + ":" + nodepath], check=True)
    volume["hostPath"]["path"] = nodepath + "/upf2.yaml"
    values["workloads"]["upf2"] = spec
    values["networks"]["upf2"] = "10.204.0.9"
    path = payload / "values.json"
    path.write_text(json.dumps(values, indent=2))
    multi.helm("upgrade", "free5gc-ha", str(t.HERE / "chart"), "-f", str(path))
    t.run("wait", "--for=condition=Ready", "pod/upf2-0", "--timeout=50s")
    if any(c["name"] == "backup" for c in spec["containers"]):
        for _ in range(50):
            try:
                owners = {nf: owner(nf) for nf in ("upf", "upf2")}
                break
            except (RuntimeError, subprocess.CalledProcessError):
                time.sleep(.2)
        else:
            raise RuntimeError("UPF owners not ready; SMF topology unchanged")
        locks = [t.run("exec", nf + "-0", "-c", slot, "--", "sh", "-ec", UPF_OWNER_STATE).split()[1]
                 for nf, slot in owners.items()]
        result["independent_upf_locks"] = len(set(locks)) == 2
        if not result["independent_upf_locks"]:
            raise RuntimeError("UPF and UPF2 share an owner lock; SMF topology unchanged")
    topology = expect(api("GET", "/upNodesLinks"), 200)
    node = copy.deepcopy(topology["upNodes"]["UPF"])
    node["nodeID"] = node["addr"] = "10.204.0.9"
    for interface in node.get("interfaces") or []:
        interface["endpoints"] = ["10.204.0.9"]
    node = json.loads(json.dumps(node).replace("10.60.", "10.62.").replace("10.61.", "10.63."))
    expect(api("POST", "/upNodesLinks", {"upNodes":{"UPF2":node}, "links":[{"A":"gNB1","B":"UPF2"}]}), 200)
    result["drain_with_live_sessions"] = expect(api("PUT", "/upNodesLinks/UPF/drain", {"draining":True}), 200)
    result["active_deletion_rejected"] = api("DELETE", "/upNodesLinks/UPF")["status"] == 409
    if result["drain_with_live_sessions"]["drained"] or not result["active_deletion_rejected"]:
        raise RuntimeError("unsafe drain boundary; no sessions released")
    result["ue2_replacement"] = t.release_check("ue2", 2)
    if not result["ue2_replacement"]["passed"]:
        raise RuntimeError("UE2 replacement affected original UE1")
    _, cp = multi.wait_pair()
    sessions = {s["Fields"]["Identifier"]:s for s in cp["Sessions"]}
    result["new_session_on_upf2"] = sessions["imsi-208930000000002"]["SelectedUPF"] == "UPF2"
    result["old_session_stays_on_upf"] = sessions["imsi-208930000000001"]["SelectedUPF"] == "UPF"
    if not result["new_session_on_upf2"] or not result["old_session_stays_on_upf"]:
        raise RuntimeError("new UPF did not take new session while preserving old placement")
    result["takeover_with_two_upfs"] = t.phase("smf", active, multi.UES)
    if not result["takeover_with_two_upfs"]["passed"]:
        raise RuntimeError("SMF takeover with two UPFs failed")
    _, cp = t.snapshot(2)
    result["draining_restored"] = cp["UPFs"]["UPF"]["Draining"]
    if not result["draining_restored"]:
        raise RuntimeError("drain state lost at takeover")
    result["ue1_replacement"] = t.release_check("ue", 2)
    if not result["ue1_replacement"]["passed"]:
        raise RuntimeError("UE1 replacement affected UE2; no UPF removed")
    _, cp = multi.wait_pair()
    if any(s["SelectedUPF"] != "UPF2" for s in cp["Sessions"]):
        raise RuntimeError("not all sessions moved through intentional release")
    result["empty_drain"] = expect(api("PUT", "/upNodesLinks/UPF/drain", {"draining":True}), 200)
    expect(api("DELETE", "/upNodesLinks/UPF"), 200)
    values["workloads"].pop("upf")
    path.write_text(json.dumps(values, indent=2))
    # Reset avoids merging the removed workload back from the previous release values.
    multi.helm("upgrade", "free5gc-ha", str(t.HERE / "chart"), "--reset-values", "-f", str(path))
    t.run("wait", "--for=delete", "pod/upf-0", "--timeout=50s")
    survivor = "backup" if active == "active" else "active"
    result["takeover_after_removal"] = t.phase("smf", survivor, multi.UES, preflight=settled_snapshot)
    _, cp = settled_snapshot(2)
    result["removed_upf_stays_removed"] = set(cp["UPFs"]) == {"UPF2"} and not json.loads(t.run("get", "pods", "-l", "app=upf", "-o", "json"))["items"]
    result["final_ping"] = ping_pair()
    result["passed"] = result["empty_drain"]["drained"] and result["takeover_after_removal"]["passed"] and result["removed_upf_stays_removed"] and all(result["final_ping"].values())


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--active",choices=("active","backup"),default="backup")
    args=parser.parse_args()
    result={"passed":False,"scope":"single Kubernetes node; two UEs; dynamic UPF addition and drain; intentional session replacements; SMF HA before and after removal"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:measure(result,args.payload.resolve(),args.active)
            except Exception as exc:result.update(passed=False,error=str(exc))
        result["scheduling"]=monitor.data
        result["passed"]=result["passed"] and monitor.data["max_sample_gap_ms"]<1000
        json.dump(result,out,indent=2);out.write("\n")
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["passed"] else 1)
