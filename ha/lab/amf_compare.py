#!/usr/bin/env python3
"""Repeat matched fresh-session control/failover trials; retain every failed trial."""
import argparse
import datetime
import json
import subprocess
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--packets", type=int, default=300)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.rounds <= 10 or not 10 <= args.packets <= 600:
        parser.error("rounds: 1..10; packets: 10..600")
    if args.output.exists():
        parser.error("output already exists; keep previous evidence and choose a new path")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "packets_per_trial": args.packets, "rounds": args.rounds, "trials": [],
              "scope": "single VM, one UE, release opt-in; reset before every trial; no concurrent builds",
              "complete": False, "passed": False}

    def save():
        temporary = args.output.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n")
        temporary.replace(args.output)

    save()
    for index in range(args.rounds):
        # Alternate ordering to avoid always measuring failover later than control.
        modes = ["control", "failover"] if index % 2 == 0 else ["failover", "control"]
        for mode in modes:
            print(f"round {index + 1}/{args.rounds}: {mode}, fresh lab reset", file=sys.stderr, flush=True)
            reset = subprocess.run(["bash", str(LAB / "ha.sh"), "reset", "release"],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=240)
            if reset.returncode:
                report["trials"].append({"round": index + 1, "mode": mode, "passed": False,
                                         "error": "lab reset/preflight failed", "detail": reset.stdout[-2500:]})
                save()
                continue
            cmd = [sys.executable, str(LAB / "amf_takeover.py"), "--packets", str(args.packets)]
            if mode == "control":
                cmd.append("--control")
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=180)
            try:
                trial = json.loads(proc.stdout)
            except json.JSONDecodeError:
                trial = {"mode": mode, "passed": False, "error": "probe did not complete", "detail": proc.stderr[-2500:]}
            trial.update(round=index + 1, exit_code=proc.returncode)
            trial["passed"] = trial.get("passed", False) and proc.returncode == 0
            report["trials"].append(trial)
            save()
            print(f"round {index + 1}: {mode} passed={trial['passed']}", file=sys.stderr, flush=True)
    report["complete"] = True
    report["passed"] = all(t["passed"] for t in report["trials"])
    save()
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
