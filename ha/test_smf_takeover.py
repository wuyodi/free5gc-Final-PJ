from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import smf_takeover
sys.path.pop(0)


class SMFTakeoverTest(unittest.TestCase):
    def test_failed_preflight_never_starts_probe_or_fault(self):
        with patch.object(smf_takeover, "run", return_value="3 packets transmitted, 0 received") as run, \
                patch.object(smf_takeover.subprocess, "Popen") as probe:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                smf_takeover.measure({}, "free5gc-smf")
            probe.assert_not_called()
            self.assertEqual(run.call_count, 1)
