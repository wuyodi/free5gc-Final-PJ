#!/usr/bin/env python3
"""Kill the lab replica primary; verify durable writes and new UE service through survivors."""
import argparse
import datetime
import json
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

import db_replica as replica
import amf_fault as fault

COMPOSE = replica.COMPOSE + ["-f", str(replica.LAB / "n2-relay.yaml"),
                            "-f", str(replica.LAB / "amf-ha.yaml"),
                            "-f", str(replica.LAB / "amf-release.yaml")]


def run(*args, timeout=60):
    return subprocess.run(COMPOSE + list(args), capture_output=True, text=True,
                          timeout=timeout, check=True).stdout


def wait_for(probe, description, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(.2)
    raise RuntimeError("timed out: " + description)


def records(path):
    return [json.loads(line[6:]) for line in path.read_text().splitlines(keepends=True)
            if line.startswith("PROBE ") and line.endswith("\n")]


def continuity_script(token):
    return '''var token=TOKEN; var c=db.getSiblingDB("ha_validation").continuity;
for(var i=0;i<100;i++) {
 try {
  assert.commandWorked(c.update({_id:token+"-"+i},{$set:{value:i}},
    {upsert:true,writeConcern:{w:"majority",j:true,wtimeout:5000}}));
  var written=Date.now();
  var found=assert.commandWorked(c.getDB().runCommand({find:"continuity",
    filter:{_id:{$in:[token+"-0",token+"-"+i]}},readConcern:{level:"majority"},maxTimeMS:2500})).cursor.firstBatch;
  assert.eq(found.length,i===0?1:2);
  assert(found.some(function(d){return d._id===token+"-0" && d.value===0;}));
  assert(found.some(function(d){return d._id===token+"-"+i && d.value===i;}));
  print("PROBE "+JSON.stringify({ok:true,index:i,written:written,at:Date.now(),read_back:true,primary:db.getMongo().getDB("admin").runCommand({isMaster:1}).primary}));
 } catch(e) {print("PROBE "+JSON.stringify({ok:false,index:i,at:Date.now()}));}
 sleep(200);
}'''.replace("TOKEN", json.dumps(token))


def measure(result):
    baseline = run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    if "3 packets transmitted, 3 received" not in baseline:
        raise RuntimeError("baseline UE ping failed; no fault injected")
    status = json.loads(replica.mongo("db", 'print(JSON.stringify(rs.status().members.map(function(m){return {name:m.name,state:m.state,health:m.health};})));'))
    if len(status) != 3 or any(m["health"] != 1 or m["state"] not in (1, 2) for m in status):
        raise RuntimeError("requires three healthy replica members")
    primaries = [m["name"].split(":")[0] for m in status if m["state"] == 1]
    if len(primaries) != 1:
        raise RuntimeError("requires exactly one primary")
    victim = primaries[0]
    observer = next(m.split(":")[0] for m in replica.MEMBERS if not m.startswith(victim + ":"))
    token = uuid.uuid4().hex
    # One client stays connected across primary loss; all successful writes use majority+journal.
    script = continuity_script(token)
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result.update(primary_before=victim, observer=observer, started_at=since)
    client = None
    killed = False
    with tempfile.TemporaryDirectory(prefix="ha-db-") as directory:
        path = Path(directory) / "client.log"
        with path.open("w") as output:
            try:
                client = subprocess.Popen(COMPOSE + ["exec", "-T", observer, "mongo", replica.URI,
                                                     "--quiet", "--eval", script], stdout=output, stderr=subprocess.STDOUT)
                wait_for(lambda: len([r for r in records(path) if r["ok"]]) >= 3, "initial majority writes", 20)
                result["fault_at_epoch_ms"] = time.time() * 1000
                killed = True
                run("kill", "-s", "SIGKILL", victim)
                post = wait_for(lambda: [r for r in records(path) if r["ok"] and r["at"] > result["fault_at_epoch_ms"]
                                        and r.get("primary", "").split(":")[0] != victim], "majority write on new primary")
                result["primary_after"] = post[0]["primary"]
                result["observed_write_recovery_ms"] = round(post[0]["at"] - result["fault_at_epoch_ms"], 3)
                ping = run("exec", "-T", "ue", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
                result["existing_session_ping"] = "5 packets transmitted, 5 received" in ping
                ue = run("logs", "--no-color", "--since", since, "ue")
                result["unplanned_registration_attempts"] = ue.count("Sending Initial Registration")
                result["unplanned_session_establishments"] = ue.count("Sending PDU Session Establishment Request")
                # Intentional fresh UE exercises authentication/subscription reads while the old primary stays down.
                fresh_since = datetime.datetime.now(datetime.timezone.utc).isoformat()
                run("restart", "ue")
                wait_for(lambda: "PDU Session establishment is successful" in run("logs", "--no-color", "--since", fresh_since, "ue"),
                         "fresh UE registration and PDU session with old primary down")
                ping = run("exec", "-T", "ue", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
                result["fresh_ue_ping"] = "5 packets transmitted, 5 received" in ping
                result["primary_still_down_during_checks"] = victim not in run("ps", "--status", "running", "--services").splitlines()
                result["passed"] = (result["existing_session_ping"] and result["fresh_ue_ping"]
                                    and result["primary_still_down_during_checks"]
                                    and not result["unplanned_registration_attempts"] and not result["unplanned_session_establishments"])
            finally:
                result["client_probes"] = records(path)
                if client is not None and client.poll() is None:
                    client.terminate()
                    try:
                        client.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        client.kill()
                        client.wait()
                if killed:
                    run("start", victim)
                    replica.initialize()
                    result["all_members_restored"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("preserve existing evidence; choose a new output path")
    result = {"passed": False, "scope": "single VM; three data-bearing MongoDB voters; primary process SIGKILL; intentional UE restart after continuity check"}
    with fault.SchedulingMonitor() as monitor:
        try:
            measure(result)
        except Exception as exc:
            result.update(passed=False, error=str(exc))
    result["scheduling"] = monitor.data
    result["environment_stall_observed"] = monitor.data["max_sample_gap_ms"] >= 1000
    result["functional_checks_passed"] = result["passed"]
    result["passed"] = result["passed"] and not result["environment_stall_observed"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "client_probes"}, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
