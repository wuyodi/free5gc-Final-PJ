import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_deploy", Path(__file__).parent / "k8s/deploy.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class K8SDeployTest(unittest.TestCase):
    def test_existing_workloads_prevent_all_changes(self):
        with patch.object(deploy.takeover, "run", return_value='{"items":[{}]}'), \
                patch.object(deploy.subprocess, "run") as mutation:
            with self.assertRaisesRegex(RuntimeError, "without changing state"):
                deploy.deploy(Path("/nonexistent"), {})
            mutation.assert_not_called()

    def test_two_owners_are_not_ready(self):
        with patch.object(deploy.takeover, "run", return_value="SMF HA owner ready"):
            self.assertFalse(deploy.owners_ready("smf"))
