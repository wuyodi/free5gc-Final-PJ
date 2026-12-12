from pathlib import Path
import json
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import ue_population as p


class PopulationTest(unittest.TestCase):
    def test_failed_takeover_or_control_operation_stops_later_faults(self):
        for fault_ok in (False, True):
            with patch.object(p.soak, 'containers', return_value={}), \
                 patch.object(p, 'owner', return_value='active'), \
                 patch.object(p.t, 'phase', return_value={'passed': fault_ok}) as phase, \
                 patch.object(p.t, 'release_check', return_value={'passed': False}) as release:
                with self.assertRaisesRegex(RuntimeError, 'no further faults'):
                    p.takeovers({}, ('ue', 'ue2', 'ue3', 'ue4'))
                self.assertEqual([c.args[0] for c in phase.call_args_list], ['amf'])
                self.assertEqual(release.call_count, int(fault_ok))

    def test_unrelated_nf_restart_invalidates_takeover(self):
        with patch.object(p.soak, 'containers', side_effect=[{'smf': 'old'}, {'smf': 'new'}]), \
             patch.object(p, 'owner', return_value='active'), \
             patch.object(p.t, 'phase', return_value={'passed': True}) as phase, \
             patch.object(p.t, 'release_check', return_value={'passed': True}):
            result = {}
            with self.assertRaisesRegex(RuntimeError, 'no further faults'):
                p.takeovers(result, ('ue', 'ue2', 'ue3', 'ue4'))
            self.assertFalse(result['takeovers']['amf']['peer_containers_preserved'])
            self.assertEqual(phase.call_count, 1)

    def test_cleanup_preserves_baseline_and_refuses_changed_live_values(self):
        baseline = {'workloads': {'ue': {}, 'ue2': {}}, 'networks': {}}
        expanded = {'workloads': dict(baseline['workloads'], ue3={}, ue4={}), 'networks': {}}
        records = [{'Fields': {'Identifier': 'imsi-' + str(208930000000000 + i)}} for i in range(1, 5)]
        def stage(path, index, preflight=None):
            path.mkdir()
            (path / 'values.json').write_text(json.dumps(expanded))
        def launch(*args, **kwargs):
            output = kwargs['stdout']
            for i in range(1, 301): output.write('[%.1f] reply icmp_seq=%d\n' % (i / 10, i))
            output.write('300 packets transmitted, 300 received\n')
            return SimpleNamespace(poll=lambda: 0, wait=lambda timeout: 0)
        def checkpoint(count):
            return ({}, {'Sessions': records[:count], 'UEs': {str(i): {'PduSessionCount': 1} for i in range(count)}})
        for changed in (False, True):
            with tempfile.TemporaryDirectory() as tmp, \
                 patch.object(p.soak, 'ready_snapshot', side_effect=checkpoint), \
                 patch.object(p.soak, 'containers', return_value={}), \
                 patch.object(p.probe, 'final_ping', return_value=True), \
                 patch.object(p.multi, 'add_ue', side_effect=stage), \
                 patch.object(p.multi, 'wait_pair') as wait, \
                 patch.object(p.multi, 'helm', side_effect=[json.dumps(baseline), json.dumps({} if changed else expanded), '']) as helm, \
                 patch.object(p, 'distinct_resources', return_value={'ip': True}), \
                 patch.object(p.t.smf, 'session_identity', side_effect=lambda cp: cp['Sessions']), \
                 patch.object(p.t, 'release_check', return_value={'passed': True}), \
                 patch.object(p.t, 'run', return_value='') as run, \
                 patch.object(p.subprocess, 'Popen', side_effect=launch):
                result = {}
                if changed:
                    with self.assertRaisesRegex(RuntimeError, 'no workload removed'):
                        p.measure(result, Path(tmp) / 'population-test', 4)
                    run.assert_not_called()
                    self.assertTrue(result['cleanup_pending'])
                else:
                    p.measure(result, Path(tmp) / 'population-test', 4)
                    self.assertTrue(result['functional_passed'])
                    self.assertFalse(result['cleanup_pending'])
                    self.assertEqual([c.args[0] for c in wait.call_args_list], [3, 2])
                    self.assertEqual(helm.call_args_list[-1].args[0], 'upgrade')

    def test_all_session_pairs_checked_including_nonadjacent_collision(self):
        records = [{'ip': {1}}, {'ip': {2}}, {'ip': {1}}]
        with patch.object(p.multi.smf_allocations, 'resource_sets', side_effect=lambda r: r):
            self.assertFalse(p.distinct_resources({'Sessions': records})['ip'])
            self.assertTrue(p.distinct_resources({'Sessions': records[:2]})['ip'])

    def test_invalid_stage_and_payload_never_read_cluster(self):
        with patch.object(p.soak, 'ready_snapshot') as snapshot:
            for count, name in ((3, 'valid'), (17, 'valid'), (4, 'Invalid_Name')):
                with self.assertRaises(ValueError):
                    p.measure({}, Path('/tmp') / name, count)
            snapshot.assert_not_called()

    def test_existing_extra_ue_or_failed_baseline_never_mutates(self):
        for values, ping in (('{"workloads":{"ue":{},"ue2":{},"ue3":{}}}', True),
                             ('{"workloads":{"ue":{},"ue2":{}}}', False)):
            with patch.object(p.soak, 'ready_snapshot', return_value=({}, {})), \
                 patch.object(p.multi, 'helm', return_value=values), \
                 patch.object(p.probe, 'final_ping', return_value=ping), \
                 patch.object(p.multi, 'add_ue') as add, patch.object(Path, 'mkdir') as mkdir:
                with self.assertRaisesRegex(RuntimeError, 'no changes made'):
                    p.measure({}, Path('/tmp/population-test'), 4)
                add.assert_not_called()
                mkdir.assert_not_called()
