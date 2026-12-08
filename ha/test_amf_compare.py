import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "lab"))
import amf_takeover as takeover
import amf_compare as compare
sys.path.pop(0)


class ComparisonTest(unittest.TestCase):
    def test_control_never_kills_or_restarts_amf(self):
        for late_radio_failure in (False, True):
            cp = {"Ready": True, "UEs": [{"Data": {"Supi": "test"}, "ULCount": 3, "DLCount": 4,
                                          "Sessions": [{"Ref": "original"}]}], "StatusSubscriptions": {}}
            commands = []

            def run(*args):
                commands.append(args)
                if args[0] in ("kill", "start"):
                    self.fail("control must not inject a fault or restart AMF")
                if args[0] == "logs":
                    if args[-1] == "free5gc-amf-backup":
                        return "HA waiting for local ownership"
                    if args[-1] == "free5gc-smf":
                        return "Handle Pdu Session Release Request"
                    if args[-1] == "ue":
                        return "PDU Session Release Command received" + ("\nRadio link failure detected" if late_radio_failure and sum(c[0] == "logs" and c[-1] == "ue" for c in commands) > 1 else "")
                    return ""
                if "ping" in args:
                    return "3 packets transmitted, 3 received"
                if "cat" in args:
                    return json.dumps(cp)
                return "test UE IP"

            with patch.object(takeover.fault, "run", side_effect=run), patch.object(takeover.time, "sleep"), \
                    patch.object(takeover.subprocess, "Popen") as process:
                process.return_value.communicate.return_value = ("10 packets transmitted, 10 received", "")
                process.return_value.poll.return_value = 0
                result = takeover.measure(control=True, packets=10)
            self.assertEqual(result["passed"], not late_radio_failure)
            self.assertFalse(result["relay_backend_reconnected"])
            self.assertIsNone(result["fault_at"])
            self.assertTrue(any("ps-release 1" in command for command in commands))

    def test_missing_ue_is_reportable_after_a_failed_takeover(self):
        self.assertEqual(takeover.counts({"UEs": None}), {})
        self.assertEqual(takeover.session_refs({"UEs": []}), {})

    def test_failed_preflight_is_retained_and_not_retried_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "results.json"
            with patch.object(sys, "argv", ["compare", "--rounds", "1", "--output", str(output)]), \
                    patch.object(compare.subprocess, "run") as run:
                run.return_value.returncode = 1
                run.return_value.stdout = "baseline failed"
                self.assertEqual(compare.main(), 1)
            result = json.loads(output.read_text())
            self.assertTrue(result["complete"])
            self.assertFalse(result["passed"])
            self.assertEqual(len(result["trials"]), 2)
            self.assertTrue(all("preflight" in t["error"] for t in result["trials"]))
            self.assertEqual(run.call_count, 2)  # no fault probe after either failed preflight
