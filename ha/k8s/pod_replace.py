#!/usr/bin/env python3
"""Replace whole AMF/SMF Pods sequentially on the same node, retaining relay and UPF."""
import argparse
import datetime
import json
from pathlib import Path
import subprocess
import time
import tempfile
import integrated
import takeover as t


def core_ips(info):
    networks = json.loads(info["metadata"]["annotations"]["k8s.v1.cni.cncf.io/network-status"])
    return sorted(ip for network in networks for ip in network.get("ips", []) if ip.startswith("10.204.0."))


def upf_peers(checkpoint):
    names = set(checkpoint['UPFs'])
    if not names or not names <= {'UPF', 'UPF2'}:
        raise RuntimeError('unknown UPF topology; no Pod replaced')
    return tuple(name.lower() for name in sorted(names))


def phase(nf, result, preflight=None):
    observe = preflight or t.snapshot
    before_a, before_s = observe(2)
    integrated.owner(nf)
    before = t.pod(nf)
    peers = {name: t.pod(name)["metadata"]["uid"] for name in ("relay", "ue", "ue2") + upf_peers(before_s)}
    for ue in ("ue", "ue2"):
        if "3 packets transmitted, 3 received" not in t.run("exec", ue + "-0", "--", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.204.0.1"):
            raise RuntimeError("baseline traffic failed; no Pod replaced")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    probes, outputs = {}, {}
    deadline = time.monotonic() + 75
    result["traffic"] = {}
    try:
        for ue in ("ue", "ue2"):
            outputs[ue] = tempfile.TemporaryFile(mode='w+')
            probes[ue] = subprocess.Popen(t.K + ["exec", ue + "-0", "--", "ping", "-D", "-n", "-c", "600", "-i", ".1", "-W", "2", "-I", "uesimtun0", "10.204.0.1"], text=True, stdout=outputs[ue], stderr=subprocess.STDOUT)
        time.sleep(.5)
        if any(probe.poll() is not None for probe in probes.values()):
            raise RuntimeError("traffic probe exited early; no Pod replaced")
        observe(2)
        start = time.monotonic()
        t.run("delete", "pod", nf + "-0", "--wait=true", "--timeout=50s")
        for _ in range(60):
            try:
                after = t.pod(nf)
                if after["metadata"]["uid"] != before["metadata"]["uid"]:
                    owner = integrated.owner(nf)
                    observe(2)
                    break
            except (subprocess.CalledProcessError, RuntimeError, KeyError):
                pass
            time.sleep(1)
        else:
            raise RuntimeError("new Pod did not restore stable state")
        result["observed_checkpoint_recovery_ms"] = round((time.monotonic() - start) * 1000, 3)
    finally:
        for ue, output in outputs.items():
            probe = probes.get(ue)
            try:
                if probe is not None:
                    try:
                        probe.wait(timeout=max(.1, deadline - time.monotonic()))
                    except subprocess.TimeoutExpired:
                        probe.kill()
                        probe.wait(timeout=5)
                output.seek(0)
                text = output.read()
                result["traffic"][ue] = dict(t.smf.fault.ping_metrics(text), all_received="600 packets transmitted, 600 received" in text)
            finally:
                output.close()
    after_a, after_s = observe(2)
    log = t.run("logs", nf + "-0", "-c", owner)
    restored = "HA restored UE bindings" in log if nf == "amf" else "SMF HA owner ready: restored sessions=2" in log and "SMF HA resumed existing PFCP association" in log
    result.update(new_pod=before["metadata"]["uid"] != after["metadata"]["uid"],
        fixed_endpoint_preserved=core_ips(before) == core_ips(after) == ["10.204.0.18" if nf == "amf" else "10.204.0.2"],
        peers_preserved=all(t.pod(name)["metadata"]["uid"] == uid for name, uid in peers.items()),
        restored=restored,
        amf_refs_preserved=t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a),
        nas_counts_preserved=t.smf.amf.counts(before_a) == t.smf.amf.counts(after_a),
        smf_identities_preserved=t.smf.session_identity(before_s) == t.smf.session_identity(after_s))
    events = {}
    for ue in ("ue", "ue2"):
        log = t.run("logs", ue + "-0", "--since-time", since)
        events[ue] = {key:log.count(value) for key,value in {"registration":"Sending Initial Registration", "authentication":"Authentication Request received", "session_establishment":"Sending PDU Session Establishment Request", "radio_failure":"Radio link failure detected"}.items()}
    result["unexpected_ue_events"] = events
    result["passed"] = all(result[k] for k in ("new_pod", "fixed_endpoint_preserved", "peers_preserved", "restored", "amf_refs_preserved", "nas_counts_preserved", "smf_identities_preserved")) and all(v["all_received"] and v["reply_window_bounded"] for v in result["traffic"].values()) and not any(v for e in events.values() for v in e.values())


def measure(result):
    for nf in ("amf", "smf"):
        print("Replacing " + nf + " Pod", flush=True)
        phase(nf, result.setdefault(nf, {"passed":False}))
        if not result[nf]["passed"]:
            raise RuntimeError(nf + " replacement failed; remaining Pods not deleted")
        # Exercise control traffic after each replacement, not only the surviving user plane.
        result[nf + "_release"] = t.release_check("ue2", 2)
        if not result[nf + "_release"]["passed"]:
            raise RuntimeError(nf + " post-replacement control operation failed")
    result["passed"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed":False, "scope":"same-node normal Pod replacement; local state, relay and UPF survive; two UEs"}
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
