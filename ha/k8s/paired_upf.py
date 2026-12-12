#!/usr/bin/env python3
"""Crash the SMF owner and UPF in one injection window; require existing-session restoration."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime
import json
from pathlib import Path
import subprocess
import threading
import time
import integrated
import takeover as t


def stable_identity(cp):
    keys = ("Ref", "Identifier", "PDUSessionID", "PDUAddress", "LocalULTeid", "LocalDLTeid", "ChargingID")
    return {s["Fields"]["Identifier"]:{k:s["Fields"][k] for k in keys} for s in cp["Sessions"]}


def measure(result):
    before_a, before_s = t.snapshot(2)
    stable_identity(before_s)
    active = integrated.owner("smf")
    backup = "backup" if active == "active" else "active"
    pods = {nf:t.pod(nf) for nf in ("amf", "smf", "upf", "relay")}
    warm_upf = any(c["name"] == "backup" for c in pods["upf"]["status"]["containerStatuses"])
    upf_owner = integrated.owner("upf") if warm_upf else "active"
    upf_backup = "backup" if upf_owner == "active" else "active"
    if warm_upf:
        standby = t.status(pods["upf"], upf_backup)
        started = standby.get("state", {}).get("running", {}).get("startedAt")
        if not started or "UPF HA waiting for local owner" not in t.run("logs", "upf-0", "-c", upf_backup, "--since-time", started):
            raise RuntimeError("UPF standby not waiting; no faults injected")
    result["upf_mode"] = "local active/backup" if warm_upf else "kubelet restart"
    victims = {"smf":t.status(pods["smf"], active), "upf":t.status(pods["upf"], upf_owner)}
    for ue in ("ue", "ue2"):
        if "3 packets transmitted, 3 received" not in t.run("exec", ue + "-0", "--", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.204.0.1"):
            raise RuntimeError("baseline traffic failed; no faults injected")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    barrier = threading.Barrier(2)
    def crash(nf):
        barrier.wait(timeout=10)
        start = time.monotonic()
        t.kill_container(victims[nf])
        return [start, time.monotonic()]
    probes = {}
    result["traffic"] = {}
    try:
        for ue in ("ue", "ue2"):
            probes[ue] = subprocess.Popen(t.K + ["exec", ue + "-0", "--", "ping", "-D", "-n", "-c", "600", "-i", ".1", "-W", "2", "-I", "uesimtun0", "10.204.0.1"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        time.sleep(.5)
        with ThreadPoolExecutor(max_workers=2) as executor:
            windows = list(executor.map(crash, ("smf", "upf")))
        result["fault_command_span_ms"] = round((max(w[1] for w in windows)-min(w[0] for w in windows))*1000,3)
    finally:
        for ue, probe in probes.items():
            try:
                output, _ = probe.communicate(timeout=75)
            except subprocess.TimeoutExpired:
                probe.kill(); output, _ = probe.communicate()
            result["traffic"][ue] = t.smf.fault.ping_metrics(output)
    after_a, after_s = t.snapshot(2)
    after = {nf:t.pod(nf) for nf in pods}
    result["pods_preserved"] = all(pods[nf]["metadata"]["uid"] == after[nf]["metadata"]["uid"] for nf in pods)
    result["standby_container_preserved"] = t.status(pods["smf"],backup)["containerID"] == t.status(after["smf"],backup)["containerID"]
    result["smf_owner_transferred"] = integrated.owner("smf") == backup
    result["upf_restarted_once"] = t.status(after["upf"],upf_owner)["restartCount"] == victims["upf"]["restartCount"]+1
    if warm_upf:
        result["upf_owner_transferred"] = integrated.owner("upf") == upf_backup
        result["upf_standby_container_preserved"] = t.status(pods["upf"], upf_backup)["containerID"] == t.status(after["upf"], upf_backup)["containerID"]
    result["amf_refs_preserved"] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a)
    result["nas_counts_preserved"] = t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a)
    result["session_identity_preserved"] = stable_identity(before_s) == stable_identity(after_s)
    log = t.run("logs","smf-0","-c",backup,"--since-time",since)
    result["restored_before_sbi"] = "SMF HA restored restarted UPF before serving SBI: sessions=2" in log
    result["unexpected_ue_events"] = {}
    for ue in ("ue","ue2"):
        log = t.run("logs",ue+"-0","--since-time",since)
        result["unexpected_ue_events"][ue] = {k:log.count(v) for k,v in {"registration":"Sending Initial Registration", "authentication":"Authentication Request received", "session_establishment":"Sending PDU Session Establishment Request", "radio_failure":"Radio link failure detected"}.items()}
    result["functional_passed"] = all(result[k] for k in ("pods_preserved","standby_container_preserved","smf_owner_transferred","upf_restarted_once","amf_refs_preserved","nas_counts_preserved","session_identity_preserved","restored_before_sbi")) and not any(v for e in result["unexpected_ue_events"].values() for v in e.values())
    if warm_upf:
        result["functional_passed"] = result["functional_passed"] and result["upf_owner_transferred"] and result["upf_standby_container_preserved"]
    result["sampled_gap_below_1s"] = all(v["reply_window_bounded"] and v["max_observed_reply_gap_ms"] is not None and v["max_observed_reply_gap_ms"]<1000 for v in result["traffic"].values())
    if result["functional_passed"]:
        result["release"] = t.release_check("ue2",2)
        result["functional_passed"] = result["release"]["passed"]
    result["passed"] = result["functional_passed"] and result["sampled_gap_below_1s"] and result["fault_command_span_ms"]<1000


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result={"passed":False,"scope":"SMF owner and UPF container SIGKILL; stable two-UE checkpoint; AMF, relay, Pod endpoints and local state survive"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result)
            except Exception as exc: result.update(passed=False,error=str(exc))
        result["scheduling"]=monitor.data
        result["passed"]=result["passed"] and monitor.data["max_sample_gap_ms"]<1000
        json.dump(result,out,indent=2);out.write("\n")
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["passed"] else 1)
