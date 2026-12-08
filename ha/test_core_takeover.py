from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import core_takeover as core
sys.path.pop(0)


class CoreTakeoverTest(unittest.TestCase):
    def test_unsettled_amf_does_not_mutate_or_kill(self):
        with patch.object(core.smf.fault, "COMPOSE", []), \
                patch.object(core, "settled_amf", return_value=False), \
                patch.object(core.allocations, "measure") as allocate, \
                patch.object(core.smf.amf, "measure") as amf, \
                patch.object(core.smf, "measure") as smf:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                core.measure({})
            allocate.assert_not_called()
            amf.assert_not_called()
            smf.assert_not_called()

    def test_failed_release_blocks_both_faults(self):
        def allocation(result, service):
            result["passed"] = True
        with patch.object(core.smf.fault, "COMPOSE", []), \
                patch.object(core, "settled_amf", side_effect=[True, False]), \
                patch.object(core.allocations, "measure", side_effect=allocation), \
                patch.object(core.smf.amf, "measure") as amf, \
                patch.object(core.smf, "measure") as smf:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                core.measure({})
            amf.assert_not_called()
            smf.assert_not_called()
