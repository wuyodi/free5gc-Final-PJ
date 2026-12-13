#!/usr/bin/env python3
"""Prepare isolated replica-set configs and initialize only the expected lab set."""
import argparse
import json
from pathlib import Path
import subprocess
import time

LAB = Path(__file__).resolve().parent
MEMBERS = ["db:27017", "db2:27017", "db3:27017"]
URI = "mongodb://" + ",".join(MEMBERS) + "/free5gc?replicaSet=cndifp&w=majority"
COMPOSE = ["docker", "compose", "-f", str(LAB / "compose.yaml"), "-f", str(LAB / "db-replica.yaml")]


def config_text(source):
    old = "mongodb://db:27017"
    if source.count(old) != 1:
        raise ValueError("expected exactly one baseline database URI")
    return source.replace(old, URI)


def prepare():
    target = LAB.parent / "runtime" / "db-config"
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ("nrf", "udr", "pcf", "chf", "webui"):
        path = name + "Cfg.yaml"
        (target / path).write_text(config_text((LAB / "config" / path).read_text()))


def mongo(member, script):
    proc = subprocess.run(COMPOSE + ["exec", "-T", member, "mongo", "--quiet", "--eval", script],
                          text=True, capture_output=True, timeout=15)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-1000:] or proc.stdout[-1000:])
    return proc.stdout.strip()


def initialize():
    cfg = {"_id": "cndifp", "members": [{"_id": i, "host": host} for i, host in enumerate(MEMBERS)]}
    # Only used by rs.initiate for an empty PR5 lab on MongoDB 4.4.30.
    # Retain the same three voters and write concern.
    cfg["settings"] = {
        "electionTimeoutMillis": 2500,
        "catchUpTimeoutMillis": 500,
        "heartbeatIntervalMillis": 500,
        "heartbeatTimeoutSecs": 10,
    }
    script = ('var s=db.adminCommand({replSetGetStatus:1});'
              'if(s.code===94){assert.commandWorked(rs.initiate(' + json.dumps(cfg) + '));}'
              'else{assert.commandWorked(s);var c=rs.conf();assert.eq(c._id,"cndifp");'
              'assert.eq(c.members.map(function(m){return m.host;}).sort(),'
              + json.dumps(sorted(MEMBERS)) + ');}')
    deadline = time.monotonic() + 90
    last = ""
    while time.monotonic() < deadline:
        try:
            mongo("db", script)
            break
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            last = str(exc)
            time.sleep(1)
    else:
        raise RuntimeError("replica initialization failed: " + last)
    while time.monotonic() < deadline:
        try:
            ready = mongo("db", 'var s=rs.status();print(s.members.filter(function(m){return m.health===1&&(m.state===1||m.state===2);}).length===3 && s.members.filter(function(m){return m.state===1;}).length===1);')
            if ready == "true":
                print("Replica set ready: three data members, one primary")
                return
        except (RuntimeError, subprocess.TimeoutExpired):
            pass
        time.sleep(1)
    raise RuntimeError("replica set did not become ready")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "init"))
    args = parser.parse_args()
    (prepare if args.action == "prepare" else initialize)()
