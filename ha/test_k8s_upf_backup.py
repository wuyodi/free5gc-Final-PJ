import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import upf_backup as upf

class UPFBackupTest(unittest.TestCase):
    def test_both_slots_share_one_lock_before_guarded_entrypoint(self):
        values = {'workloads': {'upf': {'containers': [{'name': 'active', 'image': 'local:test', 'command': ['/bin/sh', '/ha-upf-entrypoint.sh'], 'args': ['./upf', '-c', './config/upfcfg.yaml'], 'volumeMounts': [], 'ports': [{'name': 'pfcp', 'containerPort': 8805}]}], 'volumes': []}}}
        updated = upf.with_backup(values, '/opt/cndifp/releases/test')
        self.assertEqual(len(values['workloads']['upf']['containers']), 1)
        spec = updated['workloads']['upf']
        primary, backup = spec['containers']
        self.assertEqual(primary['volumeMounts'], backup['volumeMounts'])
        self.assertEqual(primary['args'], backup['args'])
        self.assertEqual(primary['command'], ['/bin/sh', '/ha-upf-owner.sh'])
        self.assertEqual(backup['command'], primary['command'])
        self.assertNotIn('ports', backup)
        self.assertEqual(next(v for v in spec['volumes'] if v['name'] == 'ha-lock')['hostPath']['path'], '/opt/cndifp/state/upf')
        with self.assertRaises(RuntimeError): upf.with_backup(updated, '/opt/cndifp/releases/other')

    def test_unsettled_checkpoint_never_mutates_deployment(self):
        with patch.object(upf.t, 'snapshot', side_effect=RuntimeError('unsettled')), patch.object(upf.m, 'helm') as helm:
            with self.assertRaises(RuntimeError): upf.enable(Path('/unused'), {})
            helm.assert_not_called()

    def test_scaled_upf_uses_a_separate_owner_lock(self):
        original = {"volumes": [{"name": "ha-lock", "hostPath": {"path": "/opt/cndifp/state/upf"}}]}
        second = upf.integrated.upf_scale.second_upf_spec(original)
        self.assertEqual(second["volumes"][0]["hostPath"]["path"], "/opt/cndifp/state/upf2")
        self.assertEqual(original["volumes"][0]["hostPath"]["path"], "/opt/cndifp/state/upf")
        with self.assertRaises(RuntimeError): upf.integrated.upf_scale.second_upf_spec(second)
