import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_upf", Path(__file__).parent / "k8s/upf_recovery.py")
upf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upf)


class K8SUPFTest(unittest.TestCase):
    def test_failed_baseline_leaves_upf_running(self):
        with patch.object(upf.t, "snapshot", return_value=({}, {})), \
                patch.object(upf.t, "run", return_value="3 packets transmitted, 0 received"), \
                patch.object(upf.t, "kill_container") as kill:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                upf.measure({})
            kill.assert_not_called()

    def test_unexpected_container_identity_is_not_killed(self):
        with patch.object(upf.t.subprocess, "run") as kill:
            with self.assertRaisesRegex(RuntimeError, "containerd identity"):
                upf.t.kill_container({"containerID": "docker://other"})
            kill.assert_not_called()
