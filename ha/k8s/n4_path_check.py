#!/usr/bin/env python3
"""Exercise both directions on a disposable, freshly staged single-node HA lab."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time


def check(kubeconfig, check_ue):
    kubectl = shutil.which("kubectl") or Path(__file__).parent / "tools/kubectl"

    def run(*args):
        return subprocess.check_output([kubectl, "--kubeconfig", kubeconfig, "-n", "free5gc-ha",
                                        *args], text=True, timeout=25)

    def agent(nf, *args):
        return run("exec", nf + "-0", "-c", "n4-route-agent", "--", *args)

    def identities():
        pods = json.loads(run("get", "pod", "smf-0", "upf-0", "-o", "json"))["items"]
        result = {}
        for pod in pods:
            name = pod["metadata"]["name"]
            statuses = pod["status"]["containerStatuses"] + pod["status"]["initContainerStatuses"]
            live = {s["name"]: (s["containerID"], s["restartCount"]) for s in statuses if s["ready"]}
            if not {"active", "backup", "n4-route-agent"} <= live.keys():
                raise RuntimeError(f"{name} needs two ready owner slots and a running N4 sidecar")
            result[name] = (pod["metadata"]["uid"], live)
        return result

    def routes(dev):
        subnet = {"net2": 202, "net3": 203}[dev]
        for nf, local, peer in (("smf", 2, 8), ("upf", 8, 2)):
            rows = json.loads(agent(nf, "ip", "-j", "-4", "route", "show", "exact", f"10.206.0.{peer}/32"))
            if len(rows) != 1 or (rows[0]["dev"], rows[0]["gateway"], rows[0]["prefsrc"]) != (
                    dev, f"10.{subnet}.0.{peer}", f"10.206.0.{local}"):
                raise RuntimeError(f"{nf} expected a single route over {dev}, found {rows}")

    def logs():
        return "".join(run("logs", "smf-0", "-c", slot) for slot in ("active", "backup"))

    def session():
        if not check_ue:
            return None
        import takeover
        run("exec", "smf-0", "-c", "backup", "--", "test", "!", "-e", "/ha-smf/dirty")
        checkpoint = run("exec", "smf-0", "-c", "backup", "--", "cat", "/ha-smf/checkpoint.json")
        ids = takeover.smf.session_identity(json.loads(checkpoint)["Payload"])
        if len(ids) != 1:
            raise RuntimeError("Expected one settled UE session")
        ping = run("exec", "ue-0", "--", "ping", "-n", "-c", "3", "-W", "2",
                   "-I", "uesimtun0", "10.204.0.1")
        if "3 packets transmitted, 3 received" not in ping:
            raise RuntimeError("UE data-plane probe failed")
        return ids

    run("wait", "--for=condition=Ready", "pod/smf-0", "pod/upf-0", "--timeout=20s")
    before = identities()
    routes("net2")
    original = session()
    previous = logs()
    if "UPF(10.206.0.8) setup association" not in previous:
        raise RuntimeError("Start with an established N4 association")
    for current, standby, subnet, slot in (("net2", "net3", 203, "b"), ("net3", "net2", 202, "a")):
        agent("smf", "ping", "-n", "-c", "1", "-W", "1", "-I", standby, f"10.{subnet}.0.8")
        # Keep the recovery timer inside the Pod even if the client disconnects.
        agent("smf", "/bin/sh", "-ec",
              'trap \'ip link set dev "$1" up\' EXIT; ip link set dev "$1" down; sleep 6', "fault", current)
        time.sleep(1)
        routes(standby)
        if identities() != before:
            raise RuntimeError("Pod replacement or container restart during failover")
        if session() != original:
            raise RuntimeError("Session identity or PFCP context changed")
        latest = logs()
        marker = f"N4 path {slot} for 10.206.0.8:8805 answered Heartbeat"
        for message in (marker, "N4 grace expired for 10.206.0.8:8805 (2s)"):
            if latest.count(message) != previous.count(message) + 1:
                raise RuntimeError(f"Expected one new log entry matching {message}")
        for message in ("Sending PFCP Association Request", "PFCP Heartbeat error", "HA UPF retaining"):
            if latest.count(message) != previous.count(message):
                raise RuntimeError(f"Unexpected association change or log rotation ({message})")
        print(f"PASS {current} -> {standby}, PFCP heartbeat confirmed, same Pods and containers", flush=True)
        previous = latest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", required=True, type=Path)
    parser.add_argument("--inject", action="store_true", required=True, help="interrupt each active SMF N4 link")
    parser.add_argument("--check-ue", action="store_true", help="also compare the SMF checkpoint and ping via UE")
    args = parser.parse_args()
    check(args.kubeconfig, args.check_ue)
