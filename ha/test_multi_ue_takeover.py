from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import multi_ue_takeover as multi
sys.path.pop(0)


class MultiUETest(unittest.TestCase):
    def test_start_only_does_not_start_dependencies(self):
        with patch.object(multi.smf, "run", return_value="container-id\n") as run, \
                patch.object(multi.subprocess, "check_output") as start:
            multi.start_only("free5gc-smf")
            run.assert_called_once_with("ps", "--all", "-q", "free5gc-smf")
            start.assert_called_once_with(["docker", "start", "container-id"], text=True, timeout=60)

    def test_start_only_rejects_missing_or_ambiguous_container(self):
        for ids in ("", "one\ntwo\n"):
            with patch.object(multi.smf, "run", return_value=ids), \
                    patch.object(multi.subprocess, "check_output") as start:
                with self.assertRaises(RuntimeError):
                    multi.start_only("free5gc-smf")
                start.assert_not_called()

    def test_exactly_two_distinct_settled_ues_required(self):
        identities = list(multi.UES.values())
        a = {"Ready": True, "UEs": [{"Data": {"Supi": identity}, "Sessions": [{}]} for identity in identities]}
        s = {"Sessions": [{"Fields": {"Identifier": identity}} for identity in identities]}
        self.assertTrue(multi.valid_pair(a, s))
        a["UEs"][1]["Data"]["Supi"] = identities[0]
        self.assertFalse(multi.valid_pair(a, s))
        a["UEs"][1]["Data"]["Supi"] = identities[1]
        a["Ready"] = False
        self.assertFalse(multi.valid_pair(a, s))

    def test_bad_snapshot_prevents_fault(self):
        with patch.object(multi, "snapshot", side_effect=RuntimeError("unsettled")), \
                patch.object(multi.smf, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "unsettled"):
                multi.phase("amf", "free5gc-amf", "free5gc-smf")
            run.assert_not_called()
