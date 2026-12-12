"""Isolated MongoDB diagnostic. No Kubernetes or UE claims."""

import signal, argparse, json, subprocess, sys, time, uuid, tempfile
from pathlib import Path
import lab

sys.path.insert(0, str(lab.K8))
import db_failover as db


def main(out):
    out.mkdir(parents=True)
    image = next(
        line.split()[1]
        for line in (lab.LAB / "db-replica.yaml").read_text().splitlines()
        if line.strip().startswith("image:")
    )
    group = "p4-db-" + uuid.uuid4().hex[:12]
    ids = {}
    storage = lab.K8 / "runtime" / group
    storage.mkdir(mode=0o700)

    def docker(*args, timeout=30):
        return subprocess.check_output(
            ["docker", *args], text=True, timeout=timeout
        ).strip()

    def mongo(n, script):
        return docker("exec", ids[n], "mongo", "--quiet", "--eval", script)

    def members(n):
        return json.loads(
            mongo(
                n,
                "print(JSON.stringify(rs.status().members.map(function(m){return {name:m.name,state:m.state,health:m.health};})));",
            )
        )

    def wait_health():
        try:
            ms = members("db")
            return ms if db.healthy(ms) else None
        except (subprocess.CalledProcessError, ValueError, KeyError):
            return None

    result = {
        "scope": "Docker only, no Kubernetes or UE",
        "image": image,
        "expected_rounds": 5,
        "rounds": [],
        "passed": False,
    }
    docker("network", "create", "--internal", group)
    try:
        for name in ("db", "db2", "db3"):
            (storage / name).mkdir()
            ids[name] = docker(
                "run",
                "--mount",
                f"type=bind,src={storage/name},dst=/data/db",
                "--detach",
                "--network",
                group,
                "--network-alias",
                name,
                "--name",
                group + "-" + name,
                "--pull=never",
                image,
                "mongod",
                "--replSet",
                "cndifp",
                "--bind_ip_all",
                "--wiredTigerCacheSizeGB",
                "0.25",
                "--oplogSize",
                "128",
                "--quiet",
            )

        def startup(n, script):
            try:
                return mongo(n, script)
            except subprocess.CalledProcessError as e:
                raise RuntimeError("startup") from e

        db.replica.mongo = startup
        db.replica.initialize()
        for i in range(5):
            ms = db.base.wait_for(wait_health, "healthy set")
            victim = next(m["name"].split(":")[0] for m in ms if m["state"] == 1)
            observer = next(n for n in ids if n != victim)
            row = dict(
                round=i + 1, primary_before=victim, members_before=ms, passed=False
            )
            result["rounds"].append(row)
            with tempfile.TemporaryDirectory() as td:
                path = Path(td) / "probe"
                uri = db.replica.URI + "&socketTimeoutMS=3000&connectTimeoutMS=2000"
                with path.open("w") as f:
                    client = subprocess.Popen(
                        [
                            "docker",
                            "exec",
                            ids[observer],
                            "mongo",
                            uri,
                            "--quiet",
                            "--eval",
                            db.base.continuity_script(uuid.uuid4().hex),
                        ],
                        stdout=f,
                        stderr=subprocess.STDOUT,
                    )
                    try:
                        db.base.wait_for(
                            lambda: len([p for p in db.base.records(path) if p["ok"]])
                            >= 3,
                            "initial writes",
                            25,
                        )
                        start = time.time() * 1000
                        row["fault_at_epoch_ms"] = start
                        docker("pause", ids[victim])
                        row["pause_confirmed"] = (
                            docker("inspect", "-f", "{{.State.Paused}}", ids[victim])
                            == "true"
                        )
                        post = db.base.wait_for(
                            lambda: [
                                p
                                for p in db.base.records(path)
                                if db.recovered(p, victim, start)
                            ],
                            "new primary majority readback",
                        )[0]
                        row.update(
                            primary_after=post["primary"],
                            majority_read_back=True,
                            observed_write_recovery_ms=round(
                                post["written"] - start, 3
                            ),
                            observed_readback_ms=round(post["at"] - start, 3),
                        )
                        row["primary_still_paused"] = (
                            docker("inspect", "-f", "{{.State.Paused}}", ids[victim])
                            == "true"
                        )
                    finally:
                        if (
                            docker("inspect", "-f", "{{.State.Paused}}", ids[victim])
                            == "true"
                        ):
                            docker("unpause", ids[victim])
                        row["resumed"] = (
                            docker("inspect", "-f", "{{.State.Paused}}", ids[victim])
                            == "false"
                        )
                        row["client_probes"] = db.base.records(path)
                        if client.poll() is None:
                            client.terminate()
                        client.wait(timeout=10)
                        row["members_after"] = db.base.wait_for(
                            wait_health, "restored voters"
                        )
                        row["all_members_restored"] = True
            row["passed"] = all(
                row[k]
                for k in (
                    "resumed",
                    "pause_confirmed",
                    "primary_still_paused",
                    "majority_read_back",
                    "all_members_restored",
                )
            )
            lab.dump(out / f"round-{i+1}.json", row)
            print(
                i + 1,
                victim,
                row["primary_after"],
                row["observed_readback_ms"],
                flush=True,
            )
            if not row["passed"]:
                raise RuntimeError("round failed")
        result["passed"] = True
    except Exception as exc:
        result["error"] = type(exc).__name__ + ": " + str(exc)[:150]
        raise
    finally:
        lab.dump(out / "db-only.json", result)
        for cid in ids.values():
            if docker("inspect", "-f", "{{.State.Paused}}", cid) == "true":
                docker("unpause", cid)
            docker("stop", "-t", "12", cid)
            docker("rm", "-v", cid)
        docker("network", "rm", group)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--inject", action="store_true", required=True)

    def interrupt(*_):
        raise InterruptedError("Diagnostic interrupted")

    signal.signal(signal.SIGTERM, interrupt)
    main(p.parse_args().output)
