from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import upf_scale
sys.path.pop(0)


class UPFScaleTest(unittest.TestCase):
    def test_bad_preflight_does_not_change_topology(self):
        with patch.object(upf_scale, "configure"), \
                patch.object(upf_scale.smf, "smf_checkpoint", return_value={"Sessions": []}), \
                patch.object(upf_scale.smf, "run") as run, \
                patch.object(upf_scale, "api") as api:
            with self.assertRaisesRegex(RuntimeError, "no topology changed"):
                upf_scale.measure({})
            run.assert_not_called()
            api.assert_not_called()
