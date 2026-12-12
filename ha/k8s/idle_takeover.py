#!/usr/bin/env python3
"""Release UE2's RAN connection, transfer NF ownership while idle, then request service."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import time
import integrated
import dn
from paired_upf import stable_identity
import takeover as t

UE2 = "imsi-208930000000002"
GNB = "UERANSIM-gnb-208-93-1"


def gnb_ue_id(listing, amf_id):
    entries = re.findall(r"ue-id:\s*(\d+)\s+ran-ngap-id:\s*(\d+)\s+amf-ngap-id:\s*(\d+)", listing)
    matches = [uid for uid, _, amf in entries if int(amf) == amf_id]
    if len(matches) != 1:
        raise RuntimeError("cannot uniquely identify UE2 gNB context; no release sent")
    return matches[0]


def deadline_time(value):
    # Normalize Go nanoseconds for Python versions that accept only microseconds.
    value = re.sub(r"(\.\d{6})\d+", r"\1", value)
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def idle_ue(cp):
    return next(u for u in cp["UEs"] if u["Data"]["Supi"] == UE2)


def status():
    return t.run("exec", "ue2-0", "--", "./nr-cli", UE2, "-e", "status")


def ping(ue, count):
    return t.run("exec", ue + "-0", "--", "ping", "-n", "-c", str(count), "-W", "2", "-I", "uesimtun0", "10.204.0.1")


def measure(result, nf="amf", wake="uplink", control=False):
    if wake not in ("uplink", "downlink"):
        raise ValueError("unsupported wake direction")
    if nf not in ("amf", "smf"):
        raise ValueError("unsupported NF")
    before_a, _ = t.snapshot(2)
    owner = integrated.owner(nf)
    standby = "backup" if owner == "active" else "active"
    before_pod = t.pod(nf)
    standby_before = t.status(before_pod, standby)
    waiting = "HA waiting for local ownership" if nf == "amf" else "SMF HA backup waiting for local owner"
    if waiting not in t.run("logs", nf + "-0", "-c", standby):
        raise RuntimeError("NF standby not waiting; no release or fault injected")
    if wake == "downlink":
        # IPv6 router solicitation on a fresh TUN can trigger an unrelated uplink wake.
        t.run("exec", "ue2-0", "--", "sysctl", "-w", "net.ipv6.conf.uesimtun0.disable_ipv6=1")
        result["ue2_tun_ipv6_disabled"] = True
    for ue in ("ue", "ue2"):
        if "3 packets transmitted, 3 received" not in ping(ue, 3):
            raise RuntimeError("baseline traffic failed; no release or fault injected")
    before_a, before_s = t.snapshot(2)
    ue_ip = next(x["Fields"]["PDUAddress"] for x in before_s["Sessions"] if x["Fields"]["Identifier"] == UE2)
    if wake == "downlink" and "3 packets transmitted, 3 received" not in dn.ping(ue_ip, 3).stdout:
        raise RuntimeError("DN baseline failed; no release or fault injected")
    if idle_ue(before_a).get("Idle") is not None:
        raise RuntimeError("baseline UE2 did not settle connected; no release sent")
    uid = gnb_ue_id(t.run("exec", "gnb-0", "--", "./nr-cli", GNB, "-e", "ue-list"), idle_ue(before_a)["AmfUEID"])
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    t.run("exec", "gnb-0", "--", "./nr-cli", GNB, "-e", "ue-release " + uid)
    for _ in range(60):
        try:
            idle_a, idle_s = t.snapshot(2)
            saved = idle_ue(idle_a).get("Idle")
            if saved and saved["Phase"] == "mobile" and "cm-state: CM-IDLE" in status():
                break
        except (RuntimeError, subprocess.CalledProcessError):
            pass
        time.sleep(.2)
    else:
        raise RuntimeError("idle checkpoint not ready; no NF fault injected")
    deadline = deadline_time(saved["Deadline"])
    if (deadline - datetime.datetime.now(datetime.timezone.utc)).total_seconds() < 120:
        raise RuntimeError("idle deadline too close for this stable-idle scenario; no fault injected")
    result["idle_checkpoint_version"] = idle_a["Version"]
    probe = subprocess.Popen(t.K + ["exec", "ue-0", "--", "ping", "-D", "-n", "-c", "300", "-i", ".1", "-W", "2", "-I", "uesimtun0", "10.204.0.1"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        time.sleep(.5)
        if not control:
            t.kill_container(t.status(before_pod, owner))
        expected_owner = owner if control else standby
        for _ in range(100):
            try:
                recovered_a, recovered_s = t.snapshot(2)
                if integrated.owner(nf) == expected_owner:
                    break
            except (RuntimeError, subprocess.CalledProcessError, KeyError):
                pass
            time.sleep(.2)
        else:
            raise RuntimeError("idle NF takeover did not complete")
        after_pod = t.pod(nf)
        log = t.run("logs", nf + "-0", "-c", standby)
        restored = "HA restored UE bindings" in log if nf == "amf" else "SMF HA owner ready: restored sessions=2" in log and "SMF HA resumed existing PFCP association" in log
        result.update(owner_transferred=not control, owner_unchanged=control and t.status(after_pod, owner)["containerID"] == t.status(before_pod, owner)["containerID"], restored=not control and restored,
            standby_container_preserved=t.status(after_pod, standby)["containerID"] == standby_before["containerID"],
            pod_preserved=after_pod["metadata"]["uid"] == before_pod["metadata"]["uid"],
            idle_preserved="cm-state: CM-IDLE" in status(),
            deadline_preserved=idle_ue(recovered_a).get("Idle") == saved,
            nas_counts_preserved=t.smf.amf.counts(idle_a) == t.smf.amf.counts(recovered_a),
            amf_refs_preserved=t.smf.amf.session_refs(idle_a) == t.smf.amf.session_refs(recovered_a),
            smf_state_preserved=t.smf.session_identity(idle_s) == t.smf.session_identity(recovered_s))
    finally:
        try:
            output, _ = probe.communicate(timeout=45)
        except subprocess.TimeoutExpired:
            probe.kill()
            output, _ = probe.communicate()
        result["ue1_traffic"] = dict(t.smf.fault.ping_metrics(output), all_received="300 packets transmitted, 300 received" in output)
    checks = (("owner_unchanged",) if control else ("restored", "owner_transferred")) + ( "standby_container_preserved", "pod_preserved", "idle_preserved", "deadline_preserved", "nas_counts_preserved", "amf_refs_preserved", "smf_state_preserved")
    if not all(result[k] for k in checks):
        raise RuntimeError("idle takeover invariants failed; UE2 not woken")
    if wake == "downlink":
        output = dn.ping(ue_ip, 10).stdout
        result["wake_ping_summary"] = re.search(r"10 packets transmitted, .*", output).group(0)
        wake_log = t.run("logs", "ue2-0", "--since-time", since)
        result["paging_before_uplink_probe"] = ("cm-state: CM-CONNECTED" in status() and "Sending Service Request due to [IDLE-PAGING]" in wake_log and "Service request required due to [IDLE-UPLINK-DATA-PENDING]" not in wake_log)
        if not result["paging_before_uplink_probe"]:
            raise RuntimeError("downlink did not prove paging; no UE2 uplink probe sent")
    else:
        output = ping("ue2", 10)
    result["wake_ping_summary"] = re.search(r"10 packets transmitted, .*", output).group(0)
    result["final_ping"] = {ue: "5 packets transmitted, 5 received" in ping(ue, 5) for ue in ("ue", "ue2")}
    after_a, after_s = t.snapshot(2)
    result["smf_identity_after_service"] = stable_identity(before_s) == stable_identity(after_s)
    if wake == "downlink":
        result["downlink_final"] = "5 packets transmitted, 5 received" in dn.ping(ue_ip, 5).stdout
    result["service_restored"] = "cm-state: CM-CONNECTED" in status() and idle_ue(after_a).get("Idle") is None
    result["original_refs_after_service"] = t.smf.amf.session_refs(before_a) == t.smf.amf.session_refs(after_a)
    log = t.run("logs", "ue2-0", "--since-time", since)
    events = {key: log.count(value) for key, value in {"registration": "Sending Initial Registration", "authentication": "Authentication Request received", "session_establishment": "Sending PDU Session Establishment Request", "service_request": "Sending Service Request"}.items()}
    result["ue2_events"] = events
    result["release"] = t.release_check("ue2", 2)
    result["passed"] = (result["ue1_traffic"]["all_received"] and result["ue1_traffic"]["reply_window_bounded"] and all(result["final_ping"].values()) and result["service_restored"] and result["original_refs_after_service"] and result["smf_identity_after_service"] and result.get("downlink_final", True) and result["release"]["passed"] and events["service_request"] == 1 and not any(events[k] for k in ("registration", "authentication", "session_establishment")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--nf", choices=("amf", "smf"), default="amf")
    parser.add_argument("--wake", choices=("uplink", "downlink"), default="uplink")
    parser.add_argument("--control", action="store_true", help="perform the same idle/wake flow without an NF fault")
    args = parser.parse_args()
    result = {"passed": False, "control": args.control, "wake": args.wake, "scope": ("no NF fault baseline" if args.control else "stable idle UE2 " + args.nf + " container takeover") + "; connected UE1, other NF, relay, UPF and local state survive"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.nf, args.wake, args.control)
            except Exception as exc:
                result.update(passed=False, error=str(exc))
        result["scheduling"] = monitor.data
        result["passed"] = result["passed"] and monitor.data["max_sample_gap_ms"] < 1000
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
