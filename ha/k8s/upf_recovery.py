#!/usr/bin/env python3
"""UPF owner SIGKILL; standby or kubelet restores the existing session while SMF survives."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import time
import takeover as t
from ha_ownership import owner


def measure(result):
    before_a, before_s = t.snapshot()
    ping = t.run("exec", "ue-0", "--", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.204.0.1")
    if "3 packets transmitted, 3 received" not in ping:
        raise RuntimeError("baseline traffic failed; no fault injected")
    before, smf_before = t.pod("upf"), t.pod("smf")
    warm = any(c["name"] == "backup" for c in before["status"]["containerStatuses"])
    slot = owner("upf") if warm else "active"
    backup = "backup" if slot == "active" else "active"
    if warm and "running" not in t.status(before, backup).get("state", {}):
        raise RuntimeError("UPF standby not running; no fault injected")
    result["upf_mode"] = "local active/backup" if warm else "kubelet restart"
    original = t.status(before, slot)
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    probe = subprocess.Popen(t.K + ["exec", "ue-0", "--", "ping", "-D", "-n", "-c", "300", "-i", ".1", "-W", "2", "-I", "uesimtun0", "10.204.0.1"],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        time.sleep(1)
        t.kill_container(original)
        traffic, _ = probe.communicate(timeout=60)
    finally:
        if probe.poll() is None:
            probe.kill()
            probe.communicate()
    result["traffic"] = t.smf.fault.ping_metrics(traffic)
    counts = re.search(r"(\d+) packets transmitted, (\d+) received", traffic)
    result["packets"] = {"sent": int(counts[1]), "received": int(counts[2])} if counts else None
    after = t.pod("upf")
    restarted = t.status(after, slot)
    result["same_pod"] = before["metadata"]["uid"] == after["metadata"]["uid"]
    result["upf_restarted"] = restarted["containerID"] != original["containerID"] and restarted["restartCount"] == original["restartCount"] + 1
    if warm:
        result["standby_took_over"] = owner("upf") == backup and t.status(before, backup)["containerID"] == t.status(after, backup)["containerID"]
    after_a, after_s = t.snapshot()
    result["amf_refs_preserved"] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a)
    result["nas_counts_preserved"] = t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a)
    keys = ("Ref", "Identifier", "PDUSessionID", "PDUAddress", "LocalULTeid", "LocalDLTeid")
    result["session_identity_preserved"] = all(before_s["Sessions"][0]["Fields"][k] == after_s["Sessions"][0]["Fields"][k] for k in keys)
    smf_after = t.pod("smf")
    result["smf_containers_unchanged"] = all(t.status(smf_before,c)["containerID"] == t.status(smf_after,c)["containerID"] for c in ("active","backup"))
    logs = "\n".join(t.run("logs", "smf-0", "-c", c, "--since-time", since) for c in ("active", "backup"))
    result["restoration_completed"] = "HA UPF restoration completed: sessions=1" in logs
    ue = t.run("logs", "ue-0", "--since-time", since)
    result["unexpected_ue_events"] = {k: ue.count(v) for k,v in {"registration":"Sending Initial Registration", "authentication":"Authentication Request received", "session_establishment":"Sending PDU Session Establishment Request", "radio_failure":"Radio link failure detected"}.items()}
    gap = result["traffic"]["max_observed_reply_gap_ms"]
    result["sampled_reply_gap_below_1s"] = result["traffic"]["reply_window_bounded"] and gap is not None and gap < 1000
    result["functional_checks_passed"] = all(result[k] for k in ("same_pod","upf_restarted","amf_refs_preserved","nas_counts_preserved","session_identity_preserved","smf_containers_unchanged","restoration_completed")) and not any(result["unexpected_ue_events"].values())
    result["functional_checks_passed"] = result["functional_checks_passed"] and (not warm or result["standby_took_over"])
    if result["functional_checks_passed"]:
        result["post_recovery_release"] = t.release_check()
        result["functional_checks_passed"] = result["post_recovery_release"]["passed"]
    result["passed"] = result["functional_checks_passed"] and result["sampled_reply_gap_below_1s"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result={"passed":False,"scope":"single Kubernetes node; UPF owner SIGKILL with standby or kubelet recovery; Pod and SMF survive; offline usage gap not restored"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result)
            except Exception as exc: result.update(passed=False,error=str(exc))
        result["scheduling"]=monitor.data
        result["passed"]=result["passed"] and monitor.data["max_sample_gap_ms"]<1000
        json.dump(result,out,indent=2);out.write("\n")
    print(json.dumps(result,indent=2))
    return 0 if result["passed"] else 1


if __name__=="__main__":
    raise SystemExit(main())
