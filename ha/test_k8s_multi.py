import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_multi", Path(__file__).parent / "k8s/multi_ue.py")
multi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(multi)


class K8SMultiTest(unittest.TestCase):
    def test_add_third_ue_keeps_both_existing_session_identities(self):
        existing = [{'Fields': {'Identifier': 'imsi-208930000000001'}},
                    {'Fields': {'Identifier': 'imsi-208930000000002'}}]
        new = {'Fields': {'Identifier': 'imsi-208930000000003'}}
        ue = {'containers': [{'volumeMounts': [{'name': 'config', 'mountPath': '/config/ue.yaml'}]}],
              'volumes': [{'name': 'config', 'hostPath': {'path': '/old/ue.yaml'}}]}
        values = {'workloads': {'ue': ue, 'ue2': {}}, 'networks': {'ue': '10.204.0.51', 'ue2': '10.204.0.52'}}
        config = 'supi: imsi-208930000000001\nimei: 356938035643809\nimeisv: 4370816125816151\n'
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(multi.t, 'snapshot', return_value=({}, {'Sessions': existing})), \
             patch.object(multi, 'wait_pair', return_value=({}, {'Sessions': existing + [new]})) as wait, \
             patch.object(multi, 'helm', return_value=json.dumps(values)), \
             patch.object(multi.subprocess, 'check_output', return_value=config), \
             patch.object(multi.subprocess, 'run'), \
             patch.object(multi.t, 'run', return_value='{"spec":{"template":{"spec":{}}}}'), \
             patch.object(multi.t.smf, 'session_identity', side_effect=lambda cp: cp['Sessions']):
            payload = Path(tmp) / 'third-ue'
            multi.add_ue(payload, 3)
            wait.assert_called_once_with(3)
            staged = json.loads((payload / 'values.json').read_text())
            self.assertEqual(staged['networks']['ue3'], '10.204.0.53')
            self.assertEqual(staged['workloads']['ue'], ue)
            self.assertIn('imsi-208930000000003', (payload / 'ue3.yaml').read_text())
            self.assertEqual(json.loads((payload / 'fixtures/webconsole-subscription-data-reg-pdu-charging-offline.json').read_text())['ueId'], 'imsi-208930000000003')

    def test_synthetic_identities_preserve_ue2_and_remain_unique(self):
        self.assertEqual(multi.subscriber(2), ('imsi-208930000000002', '356938035643817', '4370816125816152'))
        identities = [multi.subscriber(n) for n in range(2, 17)]
        for column in zip(*identities):
            self.assertEqual(len(set(column)), 15)
        for _, imei, imeisv in identities:
            self.assertEqual(len(imei), 15)
            self.assertEqual(len(imeisv), 16)
        for invalid in (1, 17):
            with self.assertRaises(ValueError): multi.subscriber(invalid)

    def test_gap_or_used_ip_never_stages_new_subscriber(self):
        values = ('{"workloads":{"ue":{}},"networks":{}}',
                  '{"workloads":{"ue":{},"ue2":{}},"networks":{"other":"10.204.0.53"}}')
        for value in values:
            with patch.object(multi.t, 'snapshot', return_value=({}, {})), \
                 patch.object(multi, 'helm', return_value=value), \
                 patch.object(multi.subprocess, 'run') as mutate, patch.object(Path, 'mkdir') as mkdir:
                with self.assertRaisesRegex(RuntimeError, 'no changes made'):
                    multi.add_ue(Path('/must-not-be-created'), 3)
                mutate.assert_not_called()
                mkdir.assert_not_called()

    def test_existing_ue2_cannot_be_overwritten(self):
        with patch.object(multi.t, "snapshot", return_value=({},{})), \
                patch.object(multi, "helm", return_value='{"workloads":{"ue2":{}}}'), \
                patch.object(multi.subprocess, "run") as mutation:
            with self.assertRaisesRegex(RuntimeError, "no changes made"):
                multi.add_ue(Path("/must-not-be-created"))
            mutation.assert_not_called()
