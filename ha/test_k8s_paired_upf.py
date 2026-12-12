import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parent / "k8s"))
spec=importlib.util.spec_from_file_location("k8s_paired_upf",Path(__file__).parent / "k8s/paired_upf.py")
paired=importlib.util.module_from_spec(spec)
spec.loader.exec_module(paired)


class PairedUPFTest(unittest.TestCase):
    def test_dirty_checkpoint_prevents_both_faults(self):
        with patch.object(paired.t,"snapshot",side_effect=RuntimeError("dirty")), patch.object(paired.t,"kill_container") as kill:
            with self.assertRaisesRegex(RuntimeError,"dirty"):
                paired.measure({})
            kill.assert_not_called()

    def test_unready_upf_backup_prevents_both_faults(self):
        pod = {"status": {"containerStatuses": [{"name": "active"}, {"name": "backup"}]}}
        with patch.object(paired.t, "snapshot", return_value=({}, {"Sessions": []})), patch.object(paired.integrated, "owner", return_value="active"), patch.object(paired.t, "pod", return_value=pod), patch.object(paired.t, "status", return_value={"state": {"waiting": {}}}), patch.object(paired.t, "kill_container") as kill:
            with self.assertRaisesRegex(RuntimeError, "UPF standby not waiting"):
                paired.measure({})
            kill.assert_not_called()
