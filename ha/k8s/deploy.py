#!/usr/bin/env python3
"""Deploy a staged payload into the empty single-node HA lab, with protocol startup gates."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import takeover
from ha_ownership import owner
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lab"))
import db_replica


def preflight():
    if json.loads(takeover.run("get", "statefulsets", "-o", "json"))["items"]:
        raise RuntimeError("existing workloads; deployment refused without changing state")
    subprocess.run(["docker", "exec", takeover.NODE, "sh", "-ec",
                    "test ! -d /opt/cndifp/state || test -z \"$(ls -A /opt/cndifp/state)\""], check=True, capture_output=True)


def wait_for(check, description):
    for _ in range(90):
        try:
            if check():
                print("Ready: " + description, flush=True)
                return
        except (RuntimeError, subprocess.CalledProcessError, KeyError, json.JSONDecodeError):
            pass
        time.sleep(1)
    raise RuntimeError("startup gate timed out: " + description)


def owners_ready(nf):
    logs = [takeover.run("logs", nf + "-0", "-c", c) for c in ("active", "backup")]
    owner = "HA owner acquired" if nf == "amf" else "SMF HA owner ready"
    waiting = "HA waiting for local ownership" if nf == "amf" else "SMF HA backup waiting for local owner"
    return sum(owner in log for log in logs) == 1 and any(waiting in log and owner not in log for log in logs)


def deploy(payload, result):
    preflight()
    values = json.loads((payload / "values.json").read_text())
    images = json.loads((payload / "images.json").read_text())
    for tag, image in images.items():
        subprocess.run(["docker", "tag", image, tag], check=True)
    archive = subprocess.Popen(["docker", "save", *images], stdout=subprocess.PIPE)
    try:
        loaded = subprocess.run(["docker", "exec", "-i", takeover.NODE, "ctr", "-n", "k8s.io", "images", "import", "--platform", "linux/amd64", "-"],
                                stdin=archive.stdout, stdout=subprocess.DEVNULL)
    finally:
        archive.stdout.close()
    if archive.wait() or loaded.returncode:
        raise RuntimeError("runtime image import failed")
    nodepath = "/opt/cndifp/releases/" + payload.name
    subprocess.run(["docker", "exec", takeover.NODE, "test", "!", "-e", nodepath], check=True)
    subprocess.run(["docker", "exec", takeover.NODE, "mkdir", "-p", "/opt/cndifp/releases"], check=True)
    subprocess.run(["docker", "cp", str(payload), takeover.NODE + ":" + nodepath], check=True)
    if values.get("n4PathHA", {}).get("enabled"):
        import n4_paths
        n4_paths.preserve_peer_ips(takeover.NODE, values["n4PathHA"])
    selected = set()

    def stage(names):
        selected.update(names)
        stage_values = dict(values, workloads={n: values["workloads"][n] for n in selected})
        path = payload / "stage.json"
        path.write_text(json.dumps(stage_values))
        subprocess.run([str(HERE / "tools/helm"), "upgrade", "--install", "free5gc-ha", str(HERE / "chart"),
            "--kubeconfig", str(HERE / "runtime/kubeconfig"), "-n", "free5gc-ha", "--create-namespace", "--reset-values", "-f", str(path)], check=True)
        for name in names:
            wait_for(lambda: all(s.get("ready") for s in takeover.pod(name)["status"].get("containerStatuses", []))
                     and bool(takeover.pod(name)["status"].get("containerStatuses")), name + " containers")

    split = values.get("splitTarget")
    if split and (split not in ("relay", "upf", "both") or takeover.NODE != "cndifp-p4-control-plane"):
        raise RuntimeError("Requires dedicated P4 cluster")
    if split:
        node = json.loads(subprocess.check_output(["docker", "inspect", takeover.NODE]))[0]
        if (node["Config"]["Labels"].get("io.x-k8s.kind.cluster") != "cndifp-p4"
                or node["HostConfig"]["NetworkMode"] != "kind"):
            raise RuntimeError("Split slots require the private P4 kind network")
    stage(["db", "db2", "db3"])
    db_replica.mongo = lambda member, script: takeover.run("exec", member + "-0", "--", "mongo", "--quiet", "--eval", script).strip()
    db_replica.initialize()
    stage(["nrf"])
    wait_for(lambda: takeover.run("exec", "nrf-0", "--", "nc", "-z", "10.204.0.10", "8000") == "", "NRF SBI")
    stage([n for n in values["workloads"] if n not in selected and n not in ("relay", "gnb", "ue", "relay-standby", "upf-standby")])
    if split in ("upf", "both"):
        wait_for(lambda: owner("upf") == "active", "primary UPF holds lock")
        stage(["upf-standby"])
        wait_for(lambda: owner("upf", True) == "active", "separate UPF standby")
    for nf in ("amf", "smf"):
        wait_for(lambda: owners_ready(nf), nf + " single owner and standby")
    if any(c["name"] == "backup" for c in values["workloads"]["upf"]["containers"]):
        wait_for(lambda: owner("upf") in ("active", "backup"), "UPF single fenced owner")
    if split in ("relay", "both"):
        # This network is inside the disposable kind node, never the VM host.
        subprocess.run(["docker", "exec", takeover.NODE, "ip", "addr", "add",
                        "10.204.0.19/32", "dev", "ha-core"], check=True)
        # kind masquerades non-Pod destinations. Preserve the configured peer
        # identity only for this single internal NGAP connection.
        subprocess.run(["docker", "exec", takeover.NODE, "ip", "route", "add",
                        "10.204.0.18/32", "dev", "ha-core", "src", "10.204.0.19"], check=True)
        subprocess.run(["docker", "exec", takeover.NODE, "iptables", "-t", "nat",
                        "-I", "POSTROUTING", "1", "-o", "ha-core", "-s", "10.204.0.19/32",
                        "-d", "10.204.0.18/32", "-p", "sctp", "--dport", "38412",
                        "-j", "ACCEPT"], check=True)
    stage(["relay"])
    relay_ha = len(values["workloads"]["relay"]["containers"]) == 2
    if split in ("relay", "both"):
        wait_for(lambda: "N2 HA listening at" in takeover.run("logs", "relay-0", "-c", "active"),
                 "primary relay SCTP listener")
        stage(["relay-standby"])
    elif relay_ha:
        wait_for(lambda: any("N2 HA listening at" in takeover.run("logs", "relay-0", "-c", slot) for slot in ("active", "backup")), "relay HA SCTP listener")
    else:
        wait_for(lambda: "N2 relay listening at" in takeover.run("logs", "relay-0"), "relay SCTP listener")
    takeover.run("apply", "-f", str(payload / "seed.json"))
    takeover.run("wait", "--for=condition=complete", "job/seed", "--timeout=50s")
    stage(["gnb"])
    wait_for(lambda: "NG Setup procedure is successful" in takeover.run("logs", "gnb-0"), "NG Setup")
    if split in ("relay", "both"):
        wait_for(lambda: owner("relay", True) == "active", "separate relay standby")
    elif relay_ha:
        wait_for(lambda: owner("relay") in ("active", "backup"), "relay single socket owner")
    stage(["ue"])
    wait_for(lambda: bool(takeover.snapshot()), "UE registration and checkpoint")
    ping = takeover.run("exec", "ue-0", "--", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.204.0.1")
    a, s = takeover.snapshot()
    result.update(amf_ready=a["Ready"], smf_clean=True, ues=len(a["UEs"]), sessions=len(s["Sessions"]),
                  ping="5 packets transmitted, 5 received" in ping)
    result["passed"] = result["ping"] and result["amf_ready"] and result["ues"] == result["sessions"] == 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed": False, "scope": "fresh single-node staged Kubernetes deployment; no failover"}
    with args.output.open("x") as out:
        try:
            deploy(args.payload.resolve(), result)
        except Exception as exc:
            result["error"] = str(exc)
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
