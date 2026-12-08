import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_checkpoint_refusal", Path(__file__).parent / "k8s/checkpoint_refusal.py")
refusal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refusal)


class RefusalTest(unittest.TestCase):
    def test_fixtures_are_private_and_do_not_overwrite_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing"
            refusal.fixture(path, "missing")
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
            self.assertTrue((path / "initialized").exists())
            self.assertFalse((path / "checkpoint.json").exists())
            with self.assertRaises(FileExistsError):
                refusal.fixture(path, "dirty")
            self.assertFalse((path / "dirty").exists())
