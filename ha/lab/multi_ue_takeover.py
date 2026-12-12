#!/usr/bin/env python3
"""Two synthetic UEs: sequential AMF/SMF failover, then release one existing session."""
import argparse
import datetime
import json
from pathlib import Path
import subprocess
import time

import smf_takeover as smf
import smf_allocations as allocations

UES = {"ue": "imsi-208930000000001", "ue2": "imsi-208930000000002"}


def configure():
    smf.COMPOSE = ["docker", "compose"]
    for name in ("compose", "n2-relay", "amf-ha", "amf-release", "upf-restoration", "smf-ha", "db-replica", "integrated", "multi-ue"):
        smf.COMPOSE += ["-f", str(smf.fault.LAB / (name + ".yaml"))]
    smf.fault.COMPOSE = smf.COMPOSE


def prepare():
    lab = smf.fault.LAB
    source = (lab / "config/ue.yaml").read_text()
    if source.count(UES["ue"]) != 1:
        raise RuntimeError("unexpected baseline UE identity")
    (lab.parent / "runtime/ue2.yaml").write_text(source.replace(UES["ue"], UES["ue2"]).replace("356938035643809", "356938035643817").replace("4370816125816151", "4370816125816152"))
    fixture = json.loads((lab / "fixtures/webconsole-subscription-data-reg-pdu-charging-offline.json").read_text())
    if fixture["ueId"] != UES["ue"]:
        raise RuntimeError("unexpected subscriber fixture")
    fixture["ueId"] = UES["ue2"]
    (lab.parent / "runtime/subscription-ue2.json").write_text(json.dumps(fixture))
    smf.run("run", "--rm", "-T", "seed", "post", "/subscription-ue2.json")
    smf.run("--profile", "ue", "up", "-d", "--no-deps", "ue2")


def valid_pair(amf, sessions):
    ues = amf.get("UEs") or []
    saved = sessions.get("Sessions") or []
    return (amf.get("Ready", False) and len(ues) == len(saved) == 2
            and {u["Data"]["Supi"] for u in ues} == set(UES.values())
            and all(len(u.get("Sessions") or []) == 1 for u in ues)
            and {s["Fields"]["Identifier"] for s in saved} == set(UES.values()))


def snapshot(service):
    smf.run("exec", "-T", "amf-endpoint", "sh", "-c", "test ! -e /ha/dirty")
    a, s = smf.amf.checkpoint(), smf.smf_checkpoint(service)
    if not valid_pair(a, s):
        raise RuntimeError("requires two settled UEs and one session each")
    return a, s


def wait_pair(service):
    for _ in range(100):
        try:
            return snapshot(service)
        except (RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError):
            time.sleep(.2)
    raise RuntimeError("two-UE checkpoint did not settle")


def ping(service):
    return "5 packets transmitted, 5 received" in smf.run("exec", "-T", service, "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.203.0.1")


def start_only(service):
    # Compose start also starts dependencies, including intentionally drained UPFs.
    cid = smf.run("ps", "--all", "-q", service).strip()
    if not cid or len(cid.splitlines()) != 1:
        raise RuntimeError("expected exactly one container for " + service)
    subprocess.check_output(["docker", "start", cid], text=True, timeout=60)


def phase(nf, active, smf_active):
    before_a, before_s = snapshot(smf_active)
    if not all(ping(ue) for ue in UES):
        raise RuntimeError("baseline traffic failed; no fault injected")
    standby = "free5gc-" + nf + ("" if active.endswith("-backup") else "-backup")
    cid = smf.run("ps", "--all", "-q", standby).strip()
    start = subprocess.check_output(["docker", "inspect", "--format", "{{.State.StartedAt}}", cid], text=True).strip()
    log = smf.run("logs", "--no-color", "--since", start, standby)
    waiting = "HA waiting for local ownership" if nf == "amf" else "SMF HA backup waiting for local owner"
    owner = "HA owner acquired" if nf == "amf" else "SMF HA owner ready"
    if waiting not in log or owner in log:
        raise RuntimeError("standby is not waiting; no fault injected")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    probes = {}
    killed = False
    try:
        for ue in UES:
            probes[ue] = subprocess.Popen(smf.COMPOSE + ["exec", "-T", ue, "ping", "-D", "-n", "-c", "300", "-i", ".1", "-W", "2", "-I", "uesimtun0", "10.203.0.1"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        time.sleep(.5)
        smf.run("kill", "-s", "SIGKILL", active)
        killed = True
        traffic = {}
        for ue, proc in probes.items():
            output, _ = proc.communicate(timeout=65)
            traffic[ue] = smf.fault.ping_metrics(output)
            traffic[ue]["all_received"] = "300 packets transmitted, 300 received" in output
        after_a, after_s = wait_pair(standby if nf == "smf" else smf_active)
        log = smf.run("logs", "--no-color", "--since", since, standby)
        restored = ("HA restored UE bindings" in log if nf == "amf" else
                    "SMF HA owner ready: restored sessions=2" in log and "SMF HA resumed existing PFCP association" in log)
        unexpected = {}
        for ue in UES:
            logs = smf.run("logs", "--no-color", "--since", since, ue)
            unexpected[ue] = {key: logs.count(value) for key, value in {
                "registration": "Sending Initial Registration", "authentication": "Authentication Request received",
                "session_establishment": "Sending PDU Session Establishment Request", "radio_failure": "Radio link failure detected"}.items()}
        result = {"victim": active, "survivor": standby, "traffic": traffic, "restored": restored,
                  "amf_refs_preserved": smf.amf.session_refs(before_a) == smf.amf.session_refs(after_a),
                  "nas_counts_preserved": smf.amf.counts(before_a) == smf.amf.counts(after_a),
                  "smf_identities_preserved": smf.session_identity(before_s) == smf.session_identity(after_s),
                  "unexpected_ue_events": unexpected}
        result["passed"] = (restored and all(x["all_received"] and x["reply_window_bounded"] for x in traffic.values())
                            and result["amf_refs_preserved"] and result["nas_counts_preserved"] and result["smf_identities_preserved"]
                            and not any(v for x in unexpected.values() for v in x.values()))
        return result
    finally:
        for proc in probes.values():
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        if killed:
            start_only(active)


def measure(result, amf_active, smf_active):
    configure()
    prepare()
    _, before = wait_pair(smf_active)
    resources = [allocations.resource_sets(s) for s in before["Sessions"]]
    result["distinct_resources"] = {k: resources[0][k].isdisjoint(resources[1][k]) for k in resources[0]}
    if not all(result["distinct_resources"].values()):
        raise RuntimeError("resource collision; no fault injected")
    for nf, active in (("amf", amf_active), ("smf", smf_active)):
        print("Starting two-UE takeover: " + nf, flush=True)
        result[nf] = phase(nf, active, smf_active)
        if not result[nf]["passed"]:
            raise RuntimeError(nf + " takeover failed; remaining faults not injected")
        print("Passed two-UE takeover: " + nf, flush=True)
    smf_active = result["smf"]["survivor"]
    _, before = snapshot(smf_active)
    original = {s["Fields"]["Identifier"]: s for s in before["Sessions"]}
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    smf.run("exec", "-T", "ue2", "./nr-cli", UES["ue2"], "-e", "ps-release 1")
    for _ in range(100):
        try:
            _, after = snapshot(smf_active)
            new = {s["Fields"]["Identifier"]: s for s in after["Sessions"]}
            if new[UES["ue2"]]["Fields"]["Ref"] != original[UES["ue2"]]["Fields"]["Ref"]:
                break
        except (RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError):
            pass
        time.sleep(.2)
    else:
        raise RuntimeError("UE2 release/replacement did not finish")
    result["ue1_preserved_after_ue2_release"] = smf.session_identity({"Sessions": [original[UES["ue"]]]}) == smf.session_identity({"Sessions": [new[UES["ue"]]]})
    result["ue2_release_command_received"] = "PDU Session Release Command received" in smf.run("logs", "--no-color", "--since", since, "ue2")
    result["final_ping"] = {ue: ping(ue) for ue in UES}
    result["passed"] = result["ue1_preserved_after_ue2_release"] and result["ue2_release_command_received"] and all(result["final_ping"].values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--amf-active", choices=("free5gc-amf", "free5gc-amf-backup"), default="free5gc-amf")
    parser.add_argument("--smf-active", choices=("free5gc-smf", "free5gc-smf-backup"), default="free5gc-smf")
    args = parser.parse_args()
    result = {"passed": False, "scope": "single VM, two synthetic UEs, active IPv4 sessions, sequential AMF/SMF SIGKILL, UPF alive"}
    with args.output.open("x") as out:
        with smf.fault.SchedulingMonitor() as monitor:
            try:
                measure(result, args.amf_active, args.smf_active)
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
