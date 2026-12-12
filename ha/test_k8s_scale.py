import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_scale", Path(__file__).parent / "k8s/upf_scale.py")
scale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scale)


class K8SScaleTest(unittest.TestCase):
    def test_unexpected_topology_never_mutates_lab(self):
        with patch.object(scale.t, "snapshot", return_value=({}, {"UPFs":{"UPF2":{}}, "Sessions":[]})), \
                patch.object(scale.multi, "helm") as helm, patch.object(scale, "api") as api:
            with self.assertRaisesRegex(RuntimeError, "no topology changed"):
                scale.measure({}, Path("/must-not-be-created"), "backup")
            helm.assert_not_called()
            api.assert_not_called()

    def test_management_error_is_not_accepted(self):
        with self.assertRaisesRegex(RuntimeError, "unexpected UPI response"):
            scale.expect({"status":409,"body":{"error":"not drained"}},200)
