from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "lab"))
import amf_release_recovery as recovery
sys.path.pop(0)


class LostReplyFaultSafetyTest(unittest.TestCase):
    def run_boundary(self, committed):
        commands = []
        state = {"released": False}
        op_id = "fixed-test-operation"

        def checkpoint():
            return {"Ready": True, "PendingRelease": {"ID": op_id},
                    "UEs": [{"Data": {"Supi": "test"}, "ULCount": 4 if state["released"] else 3, "DLCount": 3}]}

        def run(*args):
            commands.append(args)
            if args[0] == "kill":
                raise RuntimeError("injected kill failure")
            if "ps-release 1" in args:
                state["released"] = True
            if "ping" in args:
                return "3 packets transmitted, 3 received"
            if args[0] == "logs" and args[-1] == "free5gc-smf" and committed:
                return "Handle Pdu Session Release Request\nHA TEST: first release response cached; withholding reply"
            return ""

        def wait_for(probe, description, seconds=12):
            if not probe():
                raise RuntimeError("not reached: " + description)

        with patch.object(recovery.fault, "run", side_effect=run), \
                patch.object(recovery.takeover, "checkpoint", side_effect=checkpoint), \
                patch.object(recovery, "marker", side_effect=lambda: "release:" + op_id if state["released"] else ""), \
                patch.object(recovery, "wait_for", side_effect=wait_for):
            with self.assertRaises(RuntimeError):
                recovery.measure(lost_reply=True)
        return commands

    def test_no_amf_kill_until_smf_response_is_committed(self):
        commands = self.run_boundary(committed=False)
        self.assertFalse(any(c[0] in ("kill", "pause") for c in commands))

    def test_smf_unpaused_when_fault_injection_fails(self):
        commands = self.run_boundary(committed=True)
        actions = [c[0] for c in commands if c[0] in ("pause", "kill", "unpause")]
        self.assertEqual(actions, ["pause", "kill", "unpause"])
