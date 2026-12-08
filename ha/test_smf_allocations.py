from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import smf_allocations
sys.path.pop(0)


class SMFAllocationsTest(unittest.TestCase):
    def test_failed_preflight_does_not_modify_sessions(self):
        with patch.object(smf_allocations.takeover, "smf_checkpoint", return_value={"Sessions": []}), \
                patch.object(smf_allocations.takeover, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "no additional session requested"):
                smf_allocations.measure({}, "free5gc-smf-backup")
            run.assert_not_called()

    def test_resource_sets_keep_namespaces_and_shared_rules(self):
        f = {"PDUAddress": "10.60.0.1", "ChargingID": 1, "LocalULTeid": 1, "LocalDLTeid": 2,
             "LocalULTeidForSplitPDUSession": 3, "LocalDLTeidForSplitPDUSession": 4,
             "PFCPContext": {"upf": {"LocalSEID": 1, "RemoteSEID": 2, "PDRs": {
                 "1": {"FAR": {"FARID": 1}, "QER": [{"QERID": 9}]},
                 "2": {"FAR": {"FARID": 2}, "QER": [{"QERID": 9}]}}}}}
        resources = smf_allocations.resource_sets({"Fields": f})
        self.assertEqual(resources["teid"], {1, 2, 3, 4})
        self.assertEqual(resources["pdr"], {1, 2})
        self.assertEqual(resources["qer"], {9})
        self.assertFalse(resources["qer"].isdisjoint({9, 10}))
