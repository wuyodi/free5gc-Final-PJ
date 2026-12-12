import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_integrated", Path(__file__).parent / "k8s/integrated.py")
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


class IntegratedTest(unittest.TestCase):
    def test_control_plane_owner_survives_rotated_logs_and_checks_lock_identity(self):
        pod = {'status': {'containerStatuses': [{'name': 'active'}, {'name': 'backup'}]}}
        for nf in ('amf', 'smf'):
            with patch.object(suite.t, 'pod', return_value=pod), \
                 patch.object(suite.t, 'status', return_value={'state': {'running': {'startedAt': 'old'}}}), \
                 patch.object(suite.t, 'run', side_effect=['waiting 65:12', 'owner 65:12']) as run:
                self.assertEqual(suite.owner(nf), 'backup')
                self.assertTrue(all(c.args[0] == 'exec' for c in run.call_args_list))
            with patch.object(suite.t, 'pod', return_value=pod), \
                 patch.object(suite.t, 'status', return_value={'state': {'running': {}}}), \
                 patch.object(suite.t, 'run', side_effect=['owner 65:12', 'waiting 65:13']):
                with self.assertRaisesRegex(RuntimeError, 'same lock inode'):
                    suite.owner(nf)

    def test_single_relay_refused_before_faults(self):
        with patch.object(suite.t, 'snapshot'), patch.object(suite.multi_ue, 'helm', return_value='{"workloads":{}}'), patch.object(suite.upf_recovery, 'measure') as fault:
            with self.assertRaisesRegex(RuntimeError, 'two-slot relay'):
                suite.measure({}, Path('/unused'))
            fault.assert_not_called()

    def test_failed_stage_stops_later_faults(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(suite.t, "snapshot"), \
                patch.object(suite.multi_ue, "helm", return_value='{"workloads":{"relay":{"containers":[{"name":"active"},{"name":"backup"}]}}}'), \
                patch.object(suite.upf_recovery, "measure"), \
                patch.object(suite.t, "phase") as later:
            with self.assertRaisesRegex(RuntimeError, "remaining faults not injected"):
                suite.measure({}, Path(directory) / "run")
            later.assert_not_called()

    def test_ambiguous_owner_is_rejected(self):
        with patch.object(suite.t, "pod", return_value={"status":{"containerStatuses":[{"name":"active"},{"name":"backup"}]}}), \
                patch.object(suite.t, "status", return_value={"state":{"running":{"startedAt":"now"}}}), \
                patch.object(suite.t, "run", return_value="owner 65:12"):
            with self.assertRaisesRegex(RuntimeError, "exactly one"):
                suite.owner("amf")

    def test_single_remaining_backup_can_own(self):
        with patch.object(suite.t, "pod", return_value={"status":{"containerStatuses":[{"name":"backup"}]}}), \
                patch.object(suite.t, "status", return_value={"state":{"running":{"startedAt":"now"}}}), \
                patch.object(suite.t, "run", return_value="owner 65:12"):
            self.assertEqual(suite.owner("smf"), "backup")

    def test_exited_victim_does_not_hide_live_backup_owner(self):
        states = {"active": {"state": {"terminated": {"exitCode": 137}}}, "backup": {"state": {"running": {"startedAt": "now"}}}}
        with patch.object(suite.t, "pod", return_value={"status": {"containerStatuses": [{"name": name} for name in states]}}), patch.object(suite.t, "status", side_effect=lambda _, slot: states[slot]), patch.object(suite.t, "run", return_value="owner 65:12") as logs:
            self.assertEqual(suite.owner("amf"), "backup")
            self.assertEqual(logs.call_count, 1)
            self.assertIn("backup", logs.call_args.args)

    def test_upf_owner_uses_live_lock_and_rejects_split_inodes(self):
        pod = {"status": {"containerStatuses": [{"name": name} for name in ("active", "backup")]}}
        with patch.object(suite.t, "pod", return_value=pod), patch.object(suite.t, "status", return_value={"state": {"running": {"startedAt": "old"}}}), patch.object(suite.t, "run", side_effect=["owner 65:12", "waiting 65:12"]) as run:
            self.assertEqual(suite.owner("upf"), "active")
            self.assertTrue(all(call.args[0] == "exec" for call in run.call_args_list))
        with patch.object(suite.t, "pod", return_value=pod), patch.object(suite.t, "status", return_value={"state": {"running": {"startedAt": "old"}}}), patch.object(suite.t, "run", side_effect=["owner 65:12", "waiting 65:13"]):
            with self.assertRaisesRegex(RuntimeError, "same lock inode"):
                suite.owner("upf")

    def test_second_upf_observes_its_own_pod(self):
        pod = {"status": {"containerStatuses": [{"name": "active"}, {"name": "backup"}]}}
        with patch.object(suite.t, "pod", return_value=pod), patch.object(suite.t, "status", return_value={"state": {"running": {"startedAt": "now"}}}), patch.object(suite.t, "run", side_effect=["waiting 65:14", "owner 65:14"]) as run:
            self.assertEqual(suite.owner("upf2"), "backup")
            self.assertTrue(all(call.args[1] == "upf2-0" for call in run.call_args_list))
