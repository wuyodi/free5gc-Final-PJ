import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_paired_failure", Path(__file__).parent / "k8s/paired_failure.py")
paired = importlib.util.module_from_spec(spec)
spec.loader.exec_module(paired)


class PairedTest(unittest.TestCase):
    def test_one_preflight_failure_aborts_other_waiter(self):
        injected = []
        def phase(nf, active, ues, fault_barrier):
            if nf == "amf":
                raise RuntimeError("unsettled")
            fault_barrier.wait(timeout=1)
            injected.append(nf)
        with patch.object(paired.t, "snapshot"), \
                patch.object(paired.integrated, "owner", return_value="active"), \
                patch.object(paired.t, "phase", side_effect=phase), \
                patch.object(paired.t, "release_check") as release:
            result = {}
            with self.assertRaisesRegex(RuntimeError, "paired takeover failed"):
                paired.measure(result)
            self.assertEqual(injected, [])
            self.assertFalse(result["smf"]["passed"])
            release.assert_not_called()
