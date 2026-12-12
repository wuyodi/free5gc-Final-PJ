#!/usr/bin/env python3
"""Sequential active AMF/SMF container SIGKILL inside the single-node Kubernetes lab."""
import argparse
import datetime
import json
import os
NODE = "cndifp-p4-control-plane" if os.getenv("P4_CLUSTER") == "cndifp-p4" else "cndifp-ha-control-plane"
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lab"))
import smf_takeover as smf

K = [str(HERE / "tools/kubectl"), "--kubeconfig", str(HERE / "runtime/kubeconfig"), "-n", "free5gc-ha"]


def run(*args):
    return subprocess.check_output(K + list(args), text=True, stderr=subprocess.STDOUT, timeout=60)


def pod(nf):
    return json.loads(run("get", "pod", nf + "-0", "-o", "json"))


def status(info, container):
    return next(s for s in info["status"]["containerStatuses"] if s["name"] == container)


def kill_container(container_status, signal="SIGKILL"):
    if signal not in ("SIGKILL", "SIGTERM"):
        raise ValueError("unsupported test signal")
    cid = container_status["containerID"].removeprefix("containerd://")
    if not re.fullmatch(r"[a-f0-9]{64}", cid):
        raise RuntimeError("unexpected containerd identity")
    subprocess.run(["docker", "exec", NODE, "ctr", "-n", "k8s.io", "tasks", "kill", "--signal", signal, cid], check=True, capture_output=True, timeout=15)


def valid_snapshot(amf, smf_cp, expected):
    ues, sessions = amf.get("UEs") or [], smf_cp.get("Sessions") or []
    identities = {u["Data"]["Supi"] for u in ues}
    counts = {}
    for session in sessions:
        fields = session["Fields"]
        if fields.get("SdmCounted"):
            identifier = fields["Identifier"]
            counts[identifier] = counts.get(identifier, 0) + 1
    subscriptions = smf_cp.get("UEs") or {}
    subscriptions_valid = (all(ue.get("PduSessionCount") == counts.get(identifier, 0)
                               for identifier, ue in subscriptions.items())
                           and all(subscriptions.get(identifier, {}).get("PduSessionCount") == count
                                   for identifier, count in counts.items()))
    return (subscriptions_valid and amf.get("Ready", False) and len(ues) == len(sessions) == len(identities) == expected
            and identities == {r["Fields"]["Identifier"] for r in sessions}
            and all(len(u.get("Sessions") or []) == 1 for u in ues))


def snapshot(expected=1):
    saved = []
    for nf, directory in (("amf", "/ha"), ("smf", "/ha-smf")):
        run("exec", nf + "-0", "-c", "backup", "--", "sh", "-c", "test ! -e " + directory + "/dirty")
        cp = json.loads(run("exec", nf + "-0", "-c", "backup", "--", "cat", directory + "/checkpoint.json"))
        saved.append(cp if nf == "amf" else cp["Payload"])
    if not valid_snapshot(*saved, expected):
        raise RuntimeError("requires the expected distinct settled UEs and Sessions; no fault injected")
    return saved


def phase(nf, active, ues=("ue",), signal="SIGKILL", fault_barrier=None, preflight=None):
    standby = "backup" if active == "active" else "active"
    observe = preflight or snapshot
    before_a, before_s = observe(len(ues))
    for ue in ues:
        baseline = run("exec", ue + "-0", "--", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.204.0.1")
        if "3 packets transmitted, 3 received" not in baseline:
            raise RuntimeError("baseline traffic failed; no fault injected")
    before = pod(nf)
    standby_status = status(before, standby)
    log = run("logs", nf + "-0", "-c", standby, "--since-time", standby_status["state"]["running"]["startedAt"])
    waiting = "HA waiting for local ownership" if nf == "amf" else "SMF HA backup waiting for local owner"
    owner = "HA owner acquired" if nf == "amf" else "SMF HA owner ready"
    if waiting not in log or owner in log:
        raise RuntimeError("standby is not waiting; no fault injected")
    original = status(before, active)
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    probes, traffic, outputs = {}, {}, {}
    try:
        for ue in ues:
            outputs[ue] = tempfile.TemporaryFile(mode='w+')
            probes[ue] = subprocess.Popen(K + ["exec", ue + "-0", "--", "ping", "-D", "-n", "-c", "300", "-i", ".1", "-W", "2", "-I", "uesimtun0", "10.204.0.1"],
                text=True, stdout=outputs[ue], stderr=subprocess.STDOUT)
        time.sleep(.5)
        if any(probe.poll() is not None for probe in probes.values()):
            raise RuntimeError('traffic probe exited early; no fault injected')
        # Per-UE traffic preflight can take tens of seconds; refresh the state gate.
        # This is still an observation, not an atomic barrier against background transactions.
        before_a, before_s = observe(len(ues))
        if fault_barrier is not None:
            fault_barrier.wait(timeout=10)
        fault_start = time.monotonic()
        kill_container(original, signal)
        fault_end = time.monotonic()
        deadline = time.monotonic() + 60
        for ue, probe in probes.items():
            probe.wait(timeout=max(.1, deadline - time.monotonic()))
            outputs[ue].seek(0)
            output = outputs[ue].read()
            traffic[ue] = dict(smf.fault.ping_metrics(output), all_received="300 packets transmitted, 300 received" in output)
    finally:
        for probe in probes.values():
            if probe.poll() is None:
                probe.kill()
                probe.wait(timeout=5)
        for output in outputs.values():
            output.close()
    try:
        after_a, after_s = observe(len(ues))
    except Exception as exc:
        return {"passed": False, "victim": active, "survivor": standby,
                "signal": signal, "fault_injected": True,
                "fault_command_window": [fault_start, fault_end], "traffic": traffic,
                "error": "post-fault checkpoint unavailable: " + str(exc)}
    after = pod(nf)
    log = run("logs", nf + "-0", "-c", standby, "--since-time", since)
    restored = "HA restored UE bindings" in log if nf == "amf" else ("SMF HA owner ready: restored sessions=" + str(len(ues))) in log and "SMF HA resumed existing PFCP association" in log
    events = {}
    for ue in ues:
        ue_log = run("logs", ue + "-0", "--since-time", since)
        events[ue] = {k: ue_log.count(v) for k, v in {"registration": "Sending Initial Registration", "authentication": "Authentication Request received",
            "session_establishment": "Sending PDU Session Establishment Request", "radio_failure": "Radio link failure detected"}.items()}
    restarted = status(after, active)
    restarted_log = run("logs", nf + "-0", "-c", active, "--since-time", restarted["state"]["running"]["startedAt"])
    result = {"victim": active, "survivor": standby, "restored": restored, "traffic": traffic,
        "all_received": all(v["all_received"] for v in traffic.values()),
        "same_pod": before["metadata"]["uid"] == after["metadata"]["uid"],
        "same_standby_container": standby_status["containerID"] == status(after, standby)["containerID"],
        "victim_restarted_waiting": restarted["containerID"] != original["containerID"] and restarted["restartCount"] == original["restartCount"] + 1 and waiting in restarted_log and owner not in restarted_log,
        "amf_refs_preserved": smf.amf.session_refs(before_a) == smf.amf.session_refs(after_a),
        "nas_counts_preserved": smf.amf.counts(before_a) == smf.amf.counts(after_a),
        "smf_identities_preserved": smf.session_identity(before_s) == smf.session_identity(after_s), "unexpected_ue_events": events}
    result["passed"] = all(result[k] for k in ("restored", "all_received", "same_pod", "same_standby_container", "victim_restarted_waiting", "amf_refs_preserved", "nas_counts_preserved", "smf_identities_preserved")) and all(v["reply_window_bounded"] for v in traffic.values()) and not any(v for e in events.values() for v in e.values())
    result["signal"] = signal
    result["fault_command_window"] = [fault_start, fault_end]
    if signal == "SIGTERM":
        result["normal_exit"] = restarted.get("lastState", {}).get("terminated", {}).get("exitCode") == 0
        result["passed"] = result["passed"] and result["normal_exit"]
    return result


def release_check(ue="ue", expected=1, preflight=None):
    _, before = (preflight or snapshot)(expected)
    identity = {"ue": "imsi-208930000000001", "ue2": "imsi-208930000000002"}[ue]
    old = next(s["Fields"] for s in before["Sessions"] if s["Fields"]["Identifier"] == identity)
    others = lambda cp: {"Sessions": [s for s in cp["Sessions"] if s["Fields"]["Identifier"] != identity]}
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    run("exec", ue + "-0", "--", "./nr-cli", old["Identifier"], "-e", "ps-release " + str(old["PDUSessionID"]))
    for _ in range(100):
        try:
            _, after = snapshot(expected)
            current = next(s["Fields"] for s in after["Sessions"] if s["Fields"]["Identifier"] == identity)
            if current["Ref"] != old["Ref"]:
                break
        except (RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError):
            pass
        time.sleep(.2)
    else:
        raise RuntimeError("intentional release and replacement did not settle")
    log = run("logs", ue + "-0", "--since-time", since)
    ping = run("exec", ue + "-0", "--", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.204.0.1")
    result = {"intentional_release": True, "new_reference": True,
              "release_command_received": "PDU Session Release Command received" in log,
              "replacement_ping": "5 packets transmitted, 5 received" in ping}
    result["other_sessions_preserved"] = smf.session_identity(others(before)) == smf.session_identity(others(after))
    result["passed"] = result["release_command_received"] and result["replacement_ping"] and result["other_sessions_preserved"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--active", choices=("active", "backup"), default="active")
    args = parser.parse_args()
    result = {"scope": "single Kubernetes node; one UE; sequential NF container failures, Pod and relay survive", "passed": False}
    with args.output.open("x") as out:
        with smf.fault.SchedulingMonitor() as monitor:
            try:
                for nf in ("amf", "smf"):
                    result[nf] = phase(nf, args.active)
                    if not result[nf]["passed"]:
                        raise RuntimeError(nf + " takeover failed; remaining faults not injected")
                result["post_takeover_release"] = release_check()
                result["passed"] = result["post_takeover_release"]["passed"]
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
