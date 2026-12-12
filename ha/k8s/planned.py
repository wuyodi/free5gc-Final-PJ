#!/usr/bin/env python3
"""Check normal SIGTERM owner handoff with two settled UEs; Pod and relay survive."""
import argparse
import json
import subprocess
import time
from pathlib import Path
import integrated
import takeover as t
import session_soak as soak


def standby_phase(nf):
    before_a, before_s = soak.ready_snapshot(2)
    active = integrated.owner(nf)
    standby = "backup" if active == "active" else "active"
    before = t.pod(nf)
    original = t.status(before, standby)
    probes = {}
    traffic = {}
    try:
        for ue in ("ue", "ue2"):
            probes[ue] = subprocess.Popen(t.K + ["exec", ue + "-0", "--", "ping", "-D", "-n", "-c", "100", "-i", ".1", "-W", "2", "-I", "uesimtun0", "10.204.0.1"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        time.sleep(.5)
        t.kill_container(original, "SIGTERM")
        for ue, probe in probes.items():
            output, _ = probe.communicate(timeout=30)
            traffic[ue] = dict(t.smf.fault.ping_metrics(output), all_received="100 packets transmitted, 100 received" in output)
        for _ in range(30):
            after = t.pod(nf)
            restarted = t.status(after, standby)
            if restarted["containerID"] != original["containerID"] and "running" in restarted["state"]:
                break
            time.sleep(1)
        else:
            raise RuntimeError(nf + " standby did not exit and restart")
    finally:
        for probe in probes.values():
            if probe.poll() is None:
                probe.kill()
                probe.communicate()
    after_a, after_s = soak.ready_snapshot(2)
    log = t.run("logs", nf + "-0", "-c", standby, "--since-time", restarted["state"]["running"]["startedAt"])
    waiting = "HA waiting for local ownership" if nf == "amf" else "SMF HA backup waiting for local owner"
    result = {"normal_exit": restarted.get("lastState", {}).get("terminated", {}).get("exitCode") == 0,
        "owner_unchanged": integrated.owner(nf) == active and t.status(before, active)["containerID"] == t.status(after, active)["containerID"],
        "same_pod": before["metadata"]["uid"] == after["metadata"]["uid"],
        "standby_waiting": waiting in log,
        "single_restart": restarted["restartCount"] == original["restartCount"] + 1,
        "amf_refs_preserved": t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a),
        "nas_counts_preserved": t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a),
        "smf_identities_preserved": t.smf.session_identity(before_s) == t.smf.session_identity(after_s)}
    result["passed"] = all(result.values()) and all(v["all_received"] and v["reply_window_bounded"] for v in traffic.values())
    result["traffic"] = traffic
    return result


def measure(result, standby_first=False):
    soak.ready_snapshot(2)
    if standby_first:
        for nf in ("amf", "smf"):
            result[nf + "_standby"] = standby_phase(nf)
            if not result[nf + "_standby"]["passed"]:
                raise RuntimeError(nf + " standby shutdown failed; remaining signals not sent")
    for nf in ("amf", "smf"):
        result[nf] = t.phase(nf, integrated.owner(nf), ("ue", "ue2"), signal="SIGTERM", preflight=soak.ready_snapshot)
        if not result[nf]["passed"]:
            raise RuntimeError(nf + " normal handoff failed; remaining signals not sent")
    result["release"] = t.release_check("ue2", 2, preflight=soak.ready_snapshot)
    result["passed"] = result["release"]["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--standby-first", action="store_true")
    args = parser.parse_args()
    result = {"passed": False, "scope": "normal owner container termination; two UEs; same Pod and live relay; not permanent scale-in"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.standby_first)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result["scheduling"] = monitor.data
        result["passed"] = result["passed"] and monitor.data["max_sample_gap_ms"] < 1000
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
