import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
from relay_ha_config import with_backup, replace_binary
import ha_ownership as ownership
import relay_install
import relay_takeover
import relay_backend


class RelayHAConfigTest(unittest.TestCase):
    def test_backend_requires_replicated_pair_before_fault(self):
        with patch.object(relay_backend.t, 'snapshot'), patch.object(relay_backend.n, 'sctp_state', return_value={}), patch.object(relay_backend.r, 'holds_pair', return_value=False), patch.object(relay_backend.t, 'phase') as fault:
            with self.assertRaisesRegex(RuntimeError, 'not replicated'):
                relay_backend.measure({})
            fault.assert_not_called()

    def test_takeover_requires_settled_checkpoint_and_two_original_sockets(self):
        with patch.object(relay_takeover.t, 'snapshot', side_effect=RuntimeError('dirty')), patch.object(relay_takeover.t, 'kill_container') as kill:
            with self.assertRaises(RuntimeError): relay_takeover.measure({})
            kill.assert_not_called()
        state = {'relay': [['1', '100'], ['2', '101']]}
        with patch.object(relay_takeover.t, 'run', return_value='socket:[100]\nsocket:[999]\n'):
            self.assertFalse(relay_takeover.holds_pair('backup', state))
        with patch.object(relay_takeover.t, 'run', return_value='socket:[100]\nsocket:[101]\nsocket:[999]\n'):
            self.assertTrue(relay_takeover.holds_pair('backup', state))

    def test_unsettled_installation_never_reads_or_changes_deployment(self):
        with patch.object(relay_install.t, 'snapshot', side_effect=RuntimeError('unsettled')), patch.object(relay_install.m, 'helm') as helm:
            with self.assertRaisesRegex(RuntimeError, 'unsettled'):
                relay_install.install(Path('/unused'), {})
            helm.assert_not_called()

    def test_relay_requires_service_and_association_owner(self):
        pod = {'status': {'containerStatuses': [{'name': 'active'}, {'name': 'backup'}]}}
        with patch.object(ownership.t, 'pod', return_value=pod), patch.object(ownership.t, 'status', return_value={'state': {'running': {}}}):
            with patch.object(ownership.t, 'run', side_effect=['waiting 65:10', 'owner 65:10']):
                self.assertEqual(ownership.owner('relay'), 'backup')
            for states in (['starting 65:10', 'waiting 65:10'], ['owner 65:10', 'owner 65:10'], ['owner 65:10', 'waiting 65:11']):
                with patch.object(ownership.t, 'run', side_effect=states):
                    with self.assertRaises(RuntimeError): ownership.owner('relay')

    def baseline(self):
        return {'workloads': {'relay': {'containers': [{
            'name': 'active', 'image': 'local:test',
            'args': ['./n2relay', '-listen', '10.204.0.19:38412', '-backend', '10.204.0.18:38412'],
            'volumeMounts': [{'name': 'binary', 'mountPath': '/free5gc/n2relay', 'readOnly': True}]}],
            'volumes': [{'name': 'binary', 'hostPath': {'path': '/old/n2relay', 'type': 'File'}}]},
            'upf2': {'unchanged': True}}, 'networks': {'relay': '10.204.0.19'}}

    def test_slots_share_state_and_binary_but_have_distinct_identity(self):
        original = self.baseline()
        before = copy.deepcopy(original)
        result = with_backup(original, '/opt/cndifp/releases/relay-first')
        self.assertEqual(original, before)
        self.assertEqual(result['workloads']['upf2'], before['workloads']['upf2'])
        self.assertEqual(result['networks'], before['networks'])
        spec = result['workloads']['relay']
        a, b = spec['containers']
        self.assertEqual(a['command'], ['/free5gc/n2relay'])
        self.assertEqual(a['command'], b['command'])
        self.assertEqual(a['args'][:-1], b['args'][:-1])
        self.assertEqual((a['args'][-1], b['args'][-1]), ('a', 'b'))
        self.assertEqual(a['volumeMounts'], b['volumeMounts'])
        self.assertEqual(spec['volumes'][0]['hostPath']['path'], '/opt/cndifp/releases/relay-first/n2relay')
        self.assertEqual(spec['volumes'][1]['hostPath']['path'], '/opt/cndifp/state/relay')
        with self.assertRaises(RuntimeError):
            with_backup(result, '/opt/cndifp/releases/other')

    def test_unknown_endpoint_or_binary_layout_refused(self):
        for fault in ('endpoint', 'mount', 'volume'):
            values = self.baseline()
            spec = values['workloads']['relay']
            if fault == 'endpoint': spec['containers'][0]['args'][2] = '127.0.0.1:38412'
            if fault == 'mount': spec['containers'][0]['volumeMounts'] = []
            if fault == 'volume': spec['volumes'][0]['hostPath']['type'] = 'Directory'
            with self.assertRaises(RuntimeError):
                with_backup(values, '/opt/cndifp/releases/test')
        with self.assertRaises(ValueError):
            with_backup(self.baseline(), '/opt/cndifp/releases/../state')

    def test_replacement_changes_only_shared_binary(self):
        original = with_backup(self.baseline(), '/opt/cndifp/releases/old')
        before = copy.deepcopy(original)
        result = replace_binary(original, '/opt/cndifp/releases/new')
        expected = copy.deepcopy(before)
        expected['workloads']['relay']['volumes'][0]['hostPath']['path'] = '/opt/cndifp/releases/new/n2relay'
        self.assertEqual(result, expected)
        self.assertEqual(original, before)
        for fault in ('slot', 'state', 'mount'):
            broken = copy.deepcopy(original)
            spec = broken['workloads']['relay']
            if fault == 'slot': spec['containers'][1]['args'][-1] = 'a'
            if fault == 'state': spec['volumes'][1]['hostPath']['path'] = '/wrong'
            if fault == 'mount': spec['containers'][1]['volumeMounts'][0]['name'] = 'other'
            with self.assertRaises(RuntimeError): replace_binary(broken, '/opt/cndifp/releases/new')
