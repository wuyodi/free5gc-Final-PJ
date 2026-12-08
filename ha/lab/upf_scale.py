#!/usr/bin/env python3
"""Add a live UPF, drain the old one without dropping its session, and verify HA retains topology."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import time
import urllib.request
import urllib.error

import multi_ue_takeover as multi
smf = multi.smf


def api(method, path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request("http://10.203.0.2:8000/upi/v1" + path, data=body,
                                     headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return {"status": response.status, "body": json.loads(response.read() or b"{}")}
    except urllib.error.HTTPError as error:
        return {"status": error.code, "body": json.loads(error.read() or b"{}")}


def expect(response, status):
    if response["status"] != status:
        raise RuntimeError("unexpected API response: " + json.dumps(response))
    return response["body"]


def configure():
    multi.configure()
    smf.COMPOSE += ["-f", str(smf.fault.LAB / "upf-scale.yaml")]
    smf.fault.COMPOSE = smf.COMPOSE


def measure(result):
    configure()
    before = smf.smf_checkpoint("free5gc-smf")
    if len(before.get("Sessions") or []) != 1 or before["Sessions"][0]["SelectedUPF"] != "UPF":
        raise RuntimeError("requires fresh integrated lab with one session on UPF; no topology changed")
    lab = smf.fault.LAB
    source = (lab / "config/upfCfg.yaml").read_text()
    (lab.parent / "runtime/upf2.yaml").write_text(source.replace("upf.free5gc.org", "upf2.free5gc.org").replace("10.60.", "10.62.").replace("10.61.", "10.63."))
    smf.run("--profile", "tools", "up", "-d", "--no-deps", "free5gc-upf2")
    topology = expect(api("GET", "/upNodesLinks"), 200)
    node = copy.deepcopy(topology["upNodes"]["UPF"])
    node["nodeID"], node["addr"] = "10.203.0.9", "10.203.0.9"
    for interface in node.get("interfaces") or []:
        interface["endpoints"] = ["10.203.0.9"]
    node = json.loads(json.dumps(node).replace("10.60.", "10.62.").replace("10.61.", "10.63."))
    expect(api("POST", "/upNodesLinks", {"upNodes": {"UPF2": node}, "links": [{"A": "gNB1", "B": "UPF2"}]}), 200)
    result["drain_with_live_session"] = expect(api("PUT", "/upNodesLinks/UPF/drain", {"draining": True}), 200)
    result["active_deletion_rejected"] = api("DELETE", "/upNodesLinks/UPF")["status"] == 409
    result["original_ping_while_draining"] = multi.ping("ue")
    if result["drain_with_live_session"]["drained"] or not result["active_deletion_rejected"]:
        raise RuntimeError("unsafe drain boundary")
    multi.prepare()
    _, both = multi.wait_pair("free5gc-smf")
    sessions = {s["Fields"]["Identifier"]: s for s in both["Sessions"]}
    result["existing_stays_on_old_upf"] = sessions[multi.UES["ue"]]["SelectedUPF"] == "UPF"
    result["new_ue_uses_added_upf"] = sessions[multi.UES["ue2"]]["SelectedUPF"] == "UPF2"
    result["original_identity_preserved"] = smf.session_identity(before) == smf.session_identity({"Sessions": [sessions[multi.UES["ue"]]]})
    if not all(result[k] for k in ("existing_stays_on_old_upf", "new_ue_uses_added_upf", "original_identity_preserved", "original_ping_while_draining")):
        raise RuntimeError("scale-out did not preserve original session and distribute new load")
    result["takeover_with_two_upfs"] = multi.phase("smf", "free5gc-smf", "free5gc-smf")
    if not result["takeover_with_two_upfs"]["passed"]:
        raise RuntimeError("two-UPF SMF takeover failed")
    cp = smf.smf_checkpoint("free5gc-smf-backup")
    result["draining_restored"] = cp["UPFs"]["UPF"]["Draining"]
    if not result["draining_restored"]:
        raise RuntimeError("drain state lost during takeover")
    smf.run("exec", "-T", "ue", "./nr-cli", multi.UES["ue"], "-e", "ps-release 1")
    for _ in range(100):
        try:
            _, cp = multi.snapshot("free5gc-smf-backup")
            if all(s["SelectedUPF"] == "UPF2" for s in cp["Sessions"]):
                break
        except (RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError):
            pass
        time.sleep(.2)
    else:
        raise RuntimeError("old UPF did not drain after intentional session release")
    remaining_ue2 = next(s for s in cp["Sessions"] if s["Fields"]["Identifier"] == multi.UES["ue2"])
    result["ue2_preserved_during_drain"] = smf.session_identity({"Sessions": [remaining_ue2]}) == smf.session_identity({"Sessions": [sessions[multi.UES["ue2"]]]})
    if not result["ue2_preserved_during_drain"]:
        raise RuntimeError("unrelated UE2 session changed during drain; old UPF not removed")
    result["empty_drain_status"] = expect(api("PUT", "/upNodesLinks/UPF/drain", {"draining": True}), 200)
    expect(api("DELETE", "/upNodesLinks/UPF"), 200)
    smf.run("stop", "free5gc-upf")
    result["ping_after_old_upf_stopped"] = {ue: multi.ping(ue) for ue in multi.UES}
    result["takeover_after_removal"] = multi.phase("smf", "free5gc-smf-backup", "free5gc-smf-backup")
    cp = smf.smf_checkpoint("free5gc-smf")
    result["removed_upf_stays_removed"] = set(cp["UPFs"]) == {"UPF2"}
    old_id = smf.run("ps", "--all", "-q", "free5gc-upf").strip()
    result["old_upf_stays_stopped"] = subprocess.check_output(
        ["docker", "inspect", "--format", "{{.State.Running}}", old_id], text=True).strip() == "false"
    result["passed"] = (result["empty_drain_status"]["drained"] and all(result["ping_after_old_upf_stopped"].values())
                        and result["takeover_after_removal"]["passed"] and result["removed_upf_stays_removed"]
                        and result["old_upf_stays_stopped"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed": False, "scope": "single VM; dynamic second UPF; two UEs; drain retains old session until intentional release; SMF HA before and after removal"}
    with args.output.open("x") as out:
        with smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result["scheduling"] = monitor.data
        result["passed"] = result["passed"] and monitor.data["max_sample_gap_ms"] < 1000
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
