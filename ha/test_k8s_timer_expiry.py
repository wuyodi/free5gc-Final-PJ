import sys
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import timer_expiry as timer

class TimerExpiryTest(unittest.TestCase):
    def test_invalid_pause_target_never_runs(self):
        with patch.object(timer.subprocess, 'run') as run:
            for cid, signal in [('wrong', 'SIGSTOP'), ('a'*64, 'SIGKILL')]:
                with self.assertRaises(ValueError): timer.signal_container(cid, signal)
            run.assert_not_called()

    def test_unsettled_baseline_never_mutates_lab(self):
        with patch.object(timer.t, 'snapshot', side_effect=RuntimeError('unsettled')), patch.object(timer.t, 'run') as run, patch.object(timer.t, 'kill_container') as kill:
            with self.assertRaises(RuntimeError): timer.measure({})
            run.assert_not_called()
            kill.assert_not_called()

    def test_normal_timer_config_never_reregisters(self):
        with patch.object(timer.t, 'snapshot', return_value=({}, {})), patch.object(timer.t, 'run', return_value='t3512Value: 3600') as run:
            with self.assertRaises(RuntimeError): timer.measure({})
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[-2:], ('cat', '/free5gc/config/amfcfg.yaml'))

    def test_cleanup_rejects_short_timer_before_deregistration(self):
        values = {"workloads": {"amf": {"containers": [{"volumeMounts": [{"name": name, "mountPath": "/free5gc/config/amfcfg.yaml"}]} for name in ("a", "b")], "volumes": [{"name": name, "hostPath": {"path": "/test/config.yaml"}} for name in ("a", "b")]}}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "values.json"
            path.write_text(json.dumps(values))
            with patch.object(timer.subprocess, "check_output", return_value="t3512Value: 30"), patch.object(timer.t, "run") as run, patch.object(timer.m, "helm") as helm:
                with self.assertRaisesRegex(RuntimeError, "3600"):
                    timer.restore_normal(path, {})
                run.assert_not_called()
                helm.assert_not_called()
