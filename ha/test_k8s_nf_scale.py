import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_nf_scale", Path(__file__).parent / "k8s/nf_scale.py")
scale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scale)


class NFScaleTest(unittest.TestCase):
    def test_missing_pair_never_mutates_release(self):
        with patch.object(scale.t, "snapshot"), \
                patch.object(scale.multi_ue, "helm", return_value='{"workloads":{"amf":{"containers":[{"name":"backup"}]}}}') as helm:
            with self.assertRaisesRegex(RuntimeError, "no workload changed"):
                scale.measure({}, Path("/must-not-create"))
            helm.assert_called_once_with("get", "values", "free5gc-ha", "-o", "json")
