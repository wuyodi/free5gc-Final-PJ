from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import smf_baseline
sys.path.pop(0)


class SMFBaselineTest(unittest.TestCase):
    def test_missing_session_matches_actual_smf_log(self):
        self.assertTrue(smf_baseline.context_missing("[WARN] SMContext[urn:uuid:example] is not found"))
        self.assertFalse(smf_baseline.context_missing("UPF not found"))

    def test_failed_preflight_never_starts_fault_probe(self):
        with patch.object(smf_baseline.fault, "run", return_value="3 packets transmitted, 0 received"), \
                patch.object(smf_baseline.takeover, "checkpoint", return_value={"Ready": False}), \
                patch.object(smf_baseline.subprocess, "Popen") as probe:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                smf_baseline.measure({})
            probe.assert_not_called()
