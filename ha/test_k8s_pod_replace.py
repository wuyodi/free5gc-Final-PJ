import importlib.util
from pathlib import Path
import sys
import unittest
import os
import stat
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_pod_replace", Path(__file__).parent / "k8s/pod_replace.py")
replace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replace)


class PodReplaceTest(unittest.TestCase):
    def test_peers_follow_validated_upf_topology_after_drain(self):
        self.assertEqual(replace.upf_peers({'UPFs': {'UPF2': {}}}), ('upf2',))
        self.assertEqual(replace.upf_peers({'UPFs': {'UPF2': {}, 'UPF': {}}}), ('upf', 'upf2'))
        for names in ({}, {'unknown': {}}):
            with self.assertRaises(RuntimeError): replace.upf_peers({'UPFs': names})

    def test_unsettled_state_never_deletes_pod(self):
        with patch.object(replace.t, "snapshot", side_effect=RuntimeError("unsettled")), patch.object(replace.t, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "unsettled"):
                replace.phase("amf", {})
            run.assert_not_called()

    def test_failed_amf_stops_smf_replacement(self):
        with patch.object(replace, "phase") as phase, patch.object(replace.t, "release_check") as release:
            with self.assertRaisesRegex(RuntimeError, "remaining Pods not deleted"):
                replace.measure({})
            self.assertEqual(phase.call_count, 1)
            release.assert_not_called()

    def test_early_probe_exit_uses_files_and_prevents_replacement(self):
        outputs = []
        def launch(*args, **kwargs):
            output = kwargs['stdout']; outputs.append(output)
            self.assertTrue(stat.S_ISREG(os.fstat(output.fileno()).st_mode))
            output.write('probe failed')
            return SimpleNamespace(poll=lambda: 1, wait=lambda timeout: 1)
        with patch.object(replace.t, 'snapshot', return_value=({}, {'UPFs': {'UPF2': {}}})), \
             patch.object(replace.integrated, 'owner', return_value='active'), \
             patch.object(replace.t, 'pod', return_value={'metadata': {'uid': 'same'}}), \
             patch.object(replace.t, 'run', return_value='3 packets transmitted, 3 received') as run, \
             patch.object(replace.subprocess, 'Popen', side_effect=launch), patch.object(replace.time, 'sleep'):
            with self.assertRaisesRegex(RuntimeError, 'no Pod replaced'):
                replace.phase('smf', {})
            self.assertFalse(any(call.args[0] == 'delete' for call in run.call_args_list))
            self.assertTrue(all(output.closed for output in outputs))
