import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

import supervisor


class SupervisorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.processes = []
        self.files = []
        self.config = self.root / "group.json"
        self.config.write_text(json.dumps({
            name: [sys.executable, "-c", "import time; time.sleep(60)"]
            for name in ("amf", "smf", "upf")
        }))

    def events(self, member):
        path = self.root / f"{member}.log"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def wait_for(self, condition):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.02)
        self.fail("timed out waiting for supervisor event")

    def start(self, member):
        output = (self.root / f"{member}.log").open("w")
        self.files.append(output)
        process = subprocess.Popen([
            sys.executable, str(Path(supervisor.__file__)),
            "--config", str(self.config), "--cwd", str(self.root),
            "--lock", str(self.root / "group.lock"), "--member", member,
        ], stdout=output, stderr=subprocess.DEVNULL)
        self.processes.append(process)
        return process

    def started(self, member):
        return [event for event in self.events(member) if event["event"] == "started"]

    def pair(self):
        active = self.start("a")
        self.wait_for(lambda: len(self.started("a")) == 3)
        backup = self.start("b")
        self.wait_for(lambda: bool(self.events("b")))
        self.assertEqual(self.started("b"), [])
        return active, backup

    def tearDown(self):
        # Stop supervisors first, then clean children orphaned by a SIGKILL test.
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
        for process in self.processes:
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for member in ("a", "b"):
            for event in self.started(member):
                try:
                    os.killpg(event["pid"], signal.SIGKILL)
                except ProcessLookupError:
                    pass
        for output in self.files:
            output.close()
        self.tmp.cleanup()

    def test_nf_failure_stops_old_group_before_takeover(self):
        active, _ = self.pair()
        os.kill(self.started("a")[0]["pid"], signal.SIGKILL)
        self.assertEqual(active.wait(timeout=8), 1)
        self.wait_for(lambda: len(self.started("b")) == 3)
        stopped = next(e for e in self.events("a") if e["event"] == "group_stopped")
        acquired = next(e for e in self.events("b") if e["event"] == "owner_acquired")
        self.assertLessEqual(stopped["time"], acquired["time"])
        for event in self.started("a"):
            with self.assertRaises(ProcessLookupError):
                os.kill(event["pid"], 0)

    def test_killed_supervisor_cannot_create_two_active_groups(self):
        active, _ = self.pair()
        active.kill()
        active.wait(timeout=8)
        time.sleep(0.35)
        self.assertEqual(self.started("b"), [])
        # Backup only acquires ownership after ALL surviving old NFs die.
        for event in self.started("a")[:2]:
            os.kill(event["pid"], signal.SIGKILL)
        time.sleep(0.35)
        self.assertEqual(self.started("b"), [])
        os.kill(self.started("a")[2]["pid"], signal.SIGKILL)
        self.wait_for(lambda: len(self.started("b")) == 3)

    def test_graceful_shutdown_transfers_ownership(self):
        active, _ = self.pair()
        active.terminate()
        self.assertEqual(active.wait(timeout=8), 0)
        self.wait_for(lambda: len(self.started("b")) == 3)

    def test_invalid_config_is_rejected(self):
        for data in ({}, [], {"amf": "shell command"}, {"amf": [""]}):
            with self.subTest(data=data):
                self.config.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    supervisor.load_commands(self.config)

    def test_partial_start_failure_cleans_up_children(self):
        self.config.write_text(json.dumps({
            "amf": [sys.executable, "-c", "import time; time.sleep(60)"],
            "smf": ["/no-such-free5gc-executable"],
        }))
        active = self.start("a")
        self.assertEqual(active.wait(timeout=8), 1)
        for event in self.started("a"):
            with self.assertRaises(ProcessLookupError):
                os.kill(event["pid"], 0)


if __name__ == "__main__":
    unittest.main()
