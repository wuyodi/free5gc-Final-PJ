import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_planned", Path(__file__).parent / "k8s/planned.py")
planned = importlib.util.module_from_spec(spec)
spec.loader.exec_module(planned)


class PlannedTest(unittest.TestCase):
    def test_failed_standby_shutdown_stops_owner_signals(self):
        with patch.object(planned.t, "snapshot"), \
                patch.object(planned, "standby_phase", return_value={"passed":False}), \
                patch.object(planned.t, "phase") as phase:
            with self.assertRaisesRegex(RuntimeError, "standby shutdown failed"):
                planned.measure({}, standby_first=True)
            phase.assert_not_called()

    def test_failed_amf_handoff_stops_smf_and_release(self):
        with patch.object(planned.t, "snapshot"), \
                patch.object(planned.integrated, "owner", return_value="backup"), \
                patch.object(planned.t, "phase", return_value={"passed":False}) as phase, \
                patch.object(planned.t, "release_check") as release:
            with self.assertRaisesRegex(RuntimeError, "remaining signals not sent"):
                planned.measure({})
            phase.assert_called_once_with("amf", "backup", ("ue", "ue2"), signal="SIGTERM", preflight=planned.soak.ready_snapshot)
            release.assert_not_called()
