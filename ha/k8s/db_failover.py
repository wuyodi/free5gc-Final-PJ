#!/usr/bin/env python3
"""Pause the Kubernetes MongoDB primary; verify majority writes and UE service through survivors."""
import argparse
import datetime
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid
import signal
import takeover as t
import db_replica as replica

# Explicit path avoids importing this file again under the shared lab module name.
spec = importlib.util.spec_from_file_location("compose_db_failover", t.HERE.parent / "lab/db_failover.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def mongo(member, script):
    return t.run("exec", member + "-0", "--", "mongo", "--quiet", "--eval", script).strip()


def task(action, cid=None):
    command = ["docker", "exec", t.NODE, "ctr", "-n", "k8s.io", "tasks", action]
    if cid is not None:
        if not re.fullmatch(r"[a-f0-9]{64}", cid):
            raise RuntimeError("unexpected container identity")
        command.append(cid)
    return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT, timeout=15)


def paused(cid):
    return any(row.split()[0] == cid and row.split()[-1] == "PAUSED" for row in task("list").splitlines()[1:] if row.split())


def resume_task(cid):
    for _ in range(3):
        try:
            if paused(cid):
                task("resume", cid)
            if any(row.split()[0] == cid and row.split()[-1] == "RUNNING"
                   for row in task("list").splitlines() if row.split()):
                return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        time.sleep(1)
    raise RuntimeError("primary task not confirmed running after resume")


def ping():
    return "5 packets transmitted, 5 received" in t.run("exec", "ue-0", "--", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.204.0.1")


def healthy(members):
    return (sorted(m["name"] for m in members) == sorted(replica.MEMBERS)
            and sorted(m["state"] for m in members) == [1, 2, 2]
            and all(m["health"] == 1 for m in members))


def recovered(row, victim, start):
    return (row.get("ok") is True and row.get("read_back") is True
            and row.get("primary") in replica.MEMBERS
            and row["primary"].split(":")[0] != victim
            and start < row.get("written", 0) <= row["at"])


def measure(result):
    t.snapshot()
    if not ping():
        raise RuntimeError("baseline traffic failed; no fault injected")
    initial_ue = t.pod("ue")["metadata"]["uid"]
    members = json.loads(mongo("db", 'print(JSON.stringify(rs.status().members.map(function(m){return {name:m.name,state:m.state,health:m.health};})));'))
    result["members_before"] = members
    if not healthy(members):
        raise RuntimeError("requires three healthy replica members")
    primaries = [m["name"].split(":")[0] for m in members if m["state"] == 1]
    if len(primaries) != 1 or primaries[0] not in ("db","db2","db3"):
        raise RuntimeError("requires exactly one expected primary")
    victim = primaries[0]
    observer = next(n for n in ("db","db2","db3") if n != victim)
    cid = t.status(t.pod(victim), "active")["containerID"].removeprefix("containerd://")
    script = base.continuity_script(uuid.uuid4().hex)
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result.update(primary_before=victim, observer=observer, started_at=since, ue_before=initial_ue)
    # A paused server leaves TCP open; majority wtimeout does not bound a blocked socket read.
    probe_uri = replica.URI + "&socketTimeoutMS=3000&connectTimeoutMS=2000"
    result["probe_timeouts_ms"] = {"socket": 3000, "connect": 2000}
    suspended = False
    with tempfile.TemporaryDirectory(prefix="k8s-db-") as directory:
        path = Path(directory) / "client.log"
        with path.open("w") as output:
            client = subprocess.Popen(t.K + ["exec", observer + "-0", "--", "mongo", probe_uri, "--quiet", "--eval", script], stdout=output, stderr=subprocess.STDOUT)
            try:
                base.wait_for(lambda: len([r for r in base.records(path) if r["ok"]]) >= 3, "initial majority writes", 20)
                result["fault_at_epoch_ms"] = time.time() * 1000
                suspended = True
                task("pause", cid)
                if not paused(cid):
                    raise RuntimeError("primary did not pause")
                result["pause_confirmed"] = True
                post = base.wait_for(lambda: [r for r in base.records(path) if recovered(r, victim, result["fault_at_epoch_ms"])], "majority write on new primary")
                result["primary_after"] = post[0]["primary"]
                result["observed_write_recovery_ms"] = round(post[0]["written"] - result["fault_at_epoch_ms"], 3)
                result["observed_readback_ms"] = round(post[0]["at"] - result["fault_at_epoch_ms"], 3)
                result["majority_read_back"] = True
                result["existing_session_ping"] = ping()
                ue = t.run("logs", "ue-0", "--since-time", since)
                result["unplanned_registration"] = ue.count("Sending Initial Registration")
                result["unplanned_session_establishment"] = ue.count("Sending PDU Session Establishment Request")
                old_uid = t.pod("ue")["metadata"]["uid"]
                if old_uid != initial_ue or not result["existing_session_ping"] or result["unplanned_registration"] or result["unplanned_session_establishment"]:
                    raise RuntimeError("unexpected existing UE interruption")
                t.run("delete", "pod", "ue-0", "--wait=true", "--timeout=50s")
                def fresh():
                    try:
                        log = t.run("logs", "ue-0")
                        result["ue_after"] = t.pod("ue")["metadata"]["uid"]
                        return result["ue_after"] != old_uid and "Sending Initial Registration" in log and "PDU Session establishment is successful" in log
                    except (subprocess.CalledProcessError, KeyError):
                        return False
                base.wait_for(fresh, "fresh UE registration with original primary paused")
                result["fresh_ue_ping"] = ping()
                result["primary_still_paused"] = paused(cid)
                result["passed"] = all(result[k] for k in ("existing_session_ping","fresh_ue_ping","primary_still_paused")) and not result["unplanned_registration"] and not result["unplanned_session_establishment"]
            finally:
                try:
                    if suspended:
                        resume_task(cid)
                        result["resumed"] = True
                finally:
                    if client.poll() is None:
                        client.terminate()
                        try: client.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            client.kill(); client.wait()
                    result["client_probes"] = base.records(path)
                if suspended:
                    replica.mongo = mongo
                    replica.initialize()
                    result["members_after"] = json.loads(mongo("db", 'print(JSON.stringify(rs.status().members.map(function(m){return {name:m.name,state:m.state,health:m.health};})));'))
                    result["all_members_restored"] = bool(result.get("resumed")) and healthy(result["members_after"])
                    result["passed"] = result["passed"] and result["all_members_restored"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    def interrupt(*_):
        raise InterruptedError("DB experiment interrupted")
    signal.signal(signal.SIGTERM, interrupt)
    result = {"passed":False,"scope":"single Kubernetes node; primary container task paused; two surviving MongoDB voters; intentional UE Pod replacement after continuity check"}
    with args.output.open("x") as out:
        with t.smf.fault.SchedulingMonitor() as monitor:
            try: measure(result)
            except Exception as exc: result.update(passed=False,error=str(exc))
        result["scheduling"] = monitor.data
        result["passed"] = result["passed"] and monitor.data["max_sample_gap_ms"] < 1000
        json.dump(result,out,indent=2);out.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k != "client_probes"},indent=2))
    raise SystemExit(0 if result["passed"] else 1)
