from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import upf_recovery
import db_failover
sys.path.pop(0)


class RecoveryPreflightTest(unittest.TestCase):
    def test_unhealthy_ue_prevents_upf_fault(self):
        with patch.object(upf_recovery.fault, "run", return_value="3 packets transmitted, 0 received"), \
                patch.object(upf_recovery.takeover, "checkpoint", return_value={"Ready": False}), \
                patch.object(upf_recovery.subprocess, "Popen") as start:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                upf_recovery.measure({})
            start.assert_not_called()

    def test_database_reader_waits_for_complete_probe_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "probe"
            path.write_text('connection notice\nPROBE {"ok":true}\nPROBE {"ok":')
            self.assertEqual(db_failover.records(path), [{"ok": True}])
