"""Run isolated Pod cases or alternating full-stack comparisons, one new kind cluster per case."""

import argparse
import fcntl
import json
import subprocess
import probe
from pathlib import Path
import lab
import report


SPLIT = ("split-relay", "split-upf")
CONTROLS = ("smf-control", "ftp-control")


def cases(name, rounds):
    if name in SPLIT:
        return [dict(round=1, target=name[6:], variant="ha", fault="pod", run_id=name)]
    if name in CONTROLS:
        return [
            dict(round=1, target="smf", variant=v, fault="none", run_id=name + "-" + v)
            for v in ("baseline", "ha")
        ]
    if name in ("pod", "pod-both"):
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


def ftp_evidence(log):
    counts = {ue: log.count("SendCDR success: " + imsi)
              for ue, imsi in probe.UES.items()}
    errors = sum(log.count(marker) for marker in (
        "List entries error", "fail to send CDR", "File size does not match",
        "CGF Not enable", "File upload failed", "Close CDR upload",
        "FTP Re-Login", "Login FTP server fail", "Faile to ping FTP server"))
    busy = log.count("| 503 |")
    return {
        "exports_by_ue": counts,
        "successful_exports": sum(counts.values()),
        "http_503": busy,
        "transfer_errors": errors,
        "passed": all(counts.values()) and not busy and not errors,
    }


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
            diagnostic_no_ftp=args.suite == "smf-control",
            ftp_control=args.suite in ("ftp-control", "patched-ab"),
            patched_ab=args.suite == "patched-ab",
            network_cache=args.network_cache,
            split_target="both" if args.suite == "pod-both" else row["target"] if args.suite in SPLIT else None,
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
    if args.suite in (*SPLIT, *CONTROLS, "patched-ab", "pod-both") or not result["passed"]:
        # Save lab logs before recycling. Collection errors cannot change a verdict.
        names = {"amf", "smf", "chf", "ue2", "gnb", row["target"]}
        if args.suite in SPLIT:
            names.add(row["target"] + "-standby")
        if args.suite == "pod-both":
            names.update(("relay", "relay-standby", "upf", "upf-standby"))
        for name in sorted(names):
            try:
                logs = lab.kub("logs", name + "-0", "--all-containers=true",
                               "--prefix", "--timestamps", "--limit-bytes=1048576")
            except (subprocess.SubprocessError, OSError) as exc:
                logs = "Log collection failed: " + str(exc)
            (out / (name + ".log")).write_text(logs)
    if args.suite in ("ftp-control", "patched-ab"):
        log = (out / "chf.log").read_text()
        evidence = ftp_evidence(log)
        lab.dump(out / "ftp.json", evidence)
        if row["fault"] == "none" and not evidence["passed"]:
            raise RuntimeError("Missing or failed FTP export evidence; retaining the lab")
    if not report.observation(result):
        raise RuntimeError("Invalid measurement; retaining the lab")
    if row["fault"] == "none" and not result["passed"]:
        raise RuntimeError("Failed control; retaining the lab")
    recycle(prov)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("suite", choices=["pod", "pod-both", "ab", "patched-ab", *CONTROLS, *SPLIT])
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--images", type=Path)
    p.add_argument("--network-cache", type=Path, help="Optional docker save archive of the two pinned network images")
    p.add_argument("--upstream", type=Path)
    p.add_argument(
        "--upstream-commit", default="780b3f35373c8d68853a1fda6b14a58ec88bb46e"
    )
    p.add_argument("--rounds", type=int, choices=(1, 5), default=5)
    p.add_argument("--inject", action="store_true")
    p.add_argument(
        "--recycle-created",
        action="store_true",
        required=True,
        help="Remove only the new, identity-checked lab created by each completed trial",
    )
    a = p.parse_args()
    if a.suite in CONTROLS and a.inject:
        p.error("Diagnostic controls cannot inject faults")
    if a.suite not in CONTROLS and not a.inject:
        p.error("Pod and A/B suites require --inject")
    if a.suite in ("ab", "patched-ab", *CONTROLS) and not a.upstream:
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
            if a.suite == "patched-ab":
                lab.dump(a.output / f"progress-{len(results):02}.json", status)
            if a.suite in ("ab", "patched-ab") and len(results) % 12 == 0:
                errors = report.verify_design(results, len(results) // 12, patched=a.suite == "patched-ab")
                if errors:
                    raise RuntimeError(str(errors))
        status["completed"] = True
        status["all_services_passed"] = all(r["passed"] for r in results)
    except Exception as exc:
        status["error"] = str(exc)
        raise
    finally:
        lab.dump(a.output / "suite.json", status)
    if a.suite in ("pod", "pod-both", *SPLIT) and not status["all_services_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    with (lab.HERE / "lab.py").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
