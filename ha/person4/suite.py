"""Run isolated Pod cases or alternating full-stack comparisons, one new kind cluster per case."""

import argparse
import fcntl
import json
import probe
from pathlib import Path
import lab
import report


def cases(name, rounds):
    if name == "pod":
        return [
            dict(round=1, target=n, variant="ha", fault="pod", run_id="pod-" + n)
            for n in (*report.TARGETS, "relay")
        ]
    return report.plan(rounds)


def recycle(prov):
    if lab.owned(None) != prov:
        raise RuntimeError("Deployment changed during trial")
    lab.run(
        lab.K8 / "tools/kind",
        "delete",
        "cluster",
        "--name",
        "cndifp-p4",
        "--kubeconfig",
        lab.K8 / "runtime/kubeconfig",
    )
    if (
        lab.NODE
        in lab.read("docker", "ps", "-a", "--format", "{{.Names}}").splitlines()
    ):
        raise RuntimeError("Old node still present")
    for name in ("case-used", "person4.json", "kubeconfig"):
        (lab.K8 / "runtime" / name).unlink(missing_ok=True)


def trial(args, row):
    out = args.output / row["run_id"]
    deployment = out / "deployment"
    lab.fresh(
        argparse.Namespace(
            variant=row["variant"],
            output=deployment,
            images=args.images,
            upstream=args.upstream,
            upstream_commit=args.upstream_commit,
        )
    )
    prov = json.loads((deployment / "provenance.json").read_text())
    if row["variant"] == "ha":
        lab.add_ue(None)
    cmd = [
        "--provenance",
        deployment / "provenance.json",
        "--target",
        row["target"],
        "--fault",
        row["fault"],
        "--round",
        str(row["round"]),
        "--output",
        out / "probe",
    ]
    if row["fault"] != "none":
        cmd.append("--inject")
    try:
        probe.main(list(map(str, cmd)))
    except SystemExit as e:
        if e.code not in (0, 1):
            raise
    result = json.loads((out / "probe/result.json").read_text())
    if not report.observation(result):
        raise RuntimeError("Invalid measurement; retaining the lab")
    if row["fault"] == "none" and not result["passed"]:
        raise RuntimeError("Failed control; retaining the lab")
    recycle(prov)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("suite", choices=["pod", "ab"])
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--images", type=Path)
    p.add_argument("--upstream", type=Path)
    p.add_argument(
        "--upstream-commit", default="780b3f35373c8d68853a1fda6b14a58ec88bb46e"
    )
    p.add_argument("--rounds", type=int, choices=(1, 5), default=5)
    p.add_argument("--inject", action="store_true", required=True)
    p.add_argument(
        "--recycle-created",
        action="store_true",
        required=True,
        help="Remove only the new, identity-checked lab created by each completed trial",
    )
    a = p.parse_args()
    if a.suite == "ab" and not a.upstream:
        p.error("--upstream required")
    a.output = a.output.resolve()
    a.output.mkdir(parents=True)
    results = []
    status = {"suite": a.suite, "completed": False, "attempts": []}
    try:
        for row in cases(a.suite, a.rounds):
            status["attempts"].append(row)
            result = trial(a, row)
            results.append(result)
            row["service_passed"] = result["passed"]
            if a.suite == "ab" and len(results) % 12 == 0:
                errors = report.verify_design(results, len(results) // 12)
                if errors:
                    raise RuntimeError(str(errors))
        status["completed"] = True
        status["all_services_passed"] = all(r["passed"] for r in results)
    except Exception as exc:
        status["error"] = str(exc)
        raise
    finally:
        lab.dump(a.output / "suite.json", status)
    if a.suite == "pod" and not status["all_services_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    with (lab.HERE / "lab.py").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
