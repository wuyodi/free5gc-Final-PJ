from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import smf_policy_update
sys.path.pop(0)


class SMFPolicyUpdateTest(unittest.TestCase):
    def test_failed_preflight_does_not_send_callback(self):
        with patch.object(smf_policy_update.takeover, "smf_checkpoint", return_value={"Sessions": []}), \
                patch.object(smf_policy_update.urllib.request, "urlopen") as send:
            with self.assertRaisesRegex(RuntimeError, "no policy update sent"):
                smf_policy_update.measure({}, "free5gc-smf-backup")
            send.assert_not_called()
