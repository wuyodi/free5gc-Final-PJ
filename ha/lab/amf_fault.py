#!/usr/bin/env python3
"""AMF crash probe; a failed control-plane recovery must fail the test."""
import datetime
import json
from pathlib import Path
import re
import subprocess
import threading
import time

LAB = Path(__file__).resolve().parent
COMPOSE = ["docker", "compose", "-f", str(LAB / "compose.yaml"), "-f", str(LAB / "n2-relay.yaml")]


def run(*args):
    return subprocess.run(COMPOSE + list(args), check=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45).stdout


class SchedulingMonitor:
    """Independent 20 ms sampler: record execution gaps separately from wall-clock steps."""
    def __init__(self):
        self.stop = threading.Event()
        self.previous = None
        self.data = {"sample_period_ms": 20, "max_sample_gap_ms": 0,
                     "execution_gaps": [], "clock_steps": []}

    def record(self, wall, monotonic):
        if self.previous is not None:
            wall_gap = wall - self.previous[0]
            gap = monotonic - self.previous[1]
            self.data["max_sample_gap_ms"] = max(self.data["max_sample_gap_ms"], round(gap * 1000, 3))
            if gap > 0.2 and len(self.data["execution_gaps"]) < 100:
                self.data["execution_gaps"].append({"at_epoch": wall, "gap_ms": round(gap * 1000, 3)})
            if abs(wall_gap - gap) > 0.02 and len(self.data["clock_steps"]) < 100:
                self.data["clock_steps"].append({"at_epoch": wall, "step_ms": round((wall_gap - gap) * 1000, 3)})
        self.previous = wall, monotonic

    def __enter__(self):
        self.record(time.time(), time.monotonic())

        def sample():
            while not self.stop.wait(0.02):
                self.record(time.time(), time.monotonic())

        self.thread = threading.Thread(target=sample, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()

def ping_metrics(output):
    """Observed reply gaps are not an outage or one-way latency measurement."""
    replies = [(float(t), int(seq)) for t, seq in re.findall(r"\[([0-9.]+)\].*icmp_seq=(\d+)", output)]
    gaps = [round((b[0] - a[0]) * 1000, 3) for a, b in zip(replies, replies[1:])]
    rtt = re.search(r"(?:rtt|round-trip).* = ([\d.]+)/([\d.]+)/([\d.]+)/", output)
    counts = re.search(r"(\d+) packets transmitted, (\d+) received", output)
    sent = int(counts[1]) if counts else 0
    seqs = sorted({seq for _, seq in replies if 1 <= seq <= sent})
    longest = max((b - a - 1 for a, b in zip([0] + seqs, seqs + [sent + 1])), default=0)
    return {"reply_window_bounded": bool(sent and seqs and seqs[0] == 1 and seqs[-1] == sent),
            "max_observed_reply_gap_ms": max(gaps, default=None),
            "max_consecutive_missing_replies": longest if sent else None,
            "rtt_avg_ms": float(rtt[2]) if rtt else None,
            "rtt_max_ms": float(rtt[3]) if rtt else None}


def summarize(ping, ue, gnb, relay, smf, release_ue=None):
    counts = re.search(r"(\d+) packets transmitted, (\d+) received", ping)
    transmitted, received = map(int, counts.groups()) if counts else (0, 0)
    release_log = ue if release_ue is None else release_ue
    release = "PDU Session Release Command received" in release_log and "Handle Pdu Session Release Request" in smf
    result = {
        "ping_transmitted": transmitted,
        "ping_received": received,
        "new_registration_attempts": ue.count("Sending Initial Registration"),
        "new_authentication_requests": ue.count("Authentication Request received"),
        "new_session_establishment_requests": ue.count("Sending PDU Session Establishment Request"),
        "gnb_sctp_connections": gnb.count("SCTP connection established"),
        "relay_backend_reconnected": "N2 backend reconnected" in relay,
        "session_release_completed": release,
    }
    result["passed"] = (transmitted > 0 and received == transmitted and release
                        and result["relay_backend_reconnected"]
                        and not any(result[k] for k in (
                            "new_registration_attempts", "new_authentication_requests",
                            "new_session_establishment_requests", "gnb_sctp_connections")))
    return result


def main():
    # Fail before injection if the precondition is not a functioning existing session.
    initial = run("exec", "-T", "ue", "ping", "-n", "-c", "3", "-W", "2",
                  "-I", "uesimtun0", "10.203.0.1")
    if "3 packets transmitted, 3 received" not in initial:
        raise RuntimeError("baseline ping failed; no fault injected")
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    probe = subprocess.Popen(COMPOSE + ["exec", "-T", "ue", "ping", "-n", "-c", "100",
                             "-i", "0.1", "-W", "2", "-I", "uesimtun0", "10.203.0.1"],
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        time.sleep(0.5)
        run("kill", "-s", "SIGKILL", "free5gc-amf")
        run("start", "free5gc-amf")
        ping, _ = probe.communicate(timeout=30)
    finally:
        if probe.poll() is None:
            probe.kill()
            probe.communicate()
    ue_before_release = run("logs", "--no-color", "--since", since, "ue")
    run("exec", "-T", "ue", "./nr-cli", "imsi-208930000000001", "-e", "ps-release 1")
    for _ in range(20):
        time.sleep(1)
        ue = run("logs", "--no-color", "--since", since, "ue")
        if "PDU Session Release Command received" in ue:
            break
    result = summarize(ping, ue_before_release,
                       run("logs", "--no-color", "--since", since, "gnb"),
                       run("logs", "--no-color", "--since", since, "n2relay"),
                       run("logs", "--no-color", "--since", since, "free5gc-smf"), release_ue=ue)
    result["started_at"] = since
    result["scope"] = "AMF process restart; same container; not active/backup or host failover"
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
