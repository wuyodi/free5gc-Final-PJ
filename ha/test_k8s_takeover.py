import importlib.util
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("k8s_takeover", Path(__file__).parent / "k8s/takeover.py")
takeover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(takeover)


class K8STakeoverTest(unittest.TestCase):
    def test_multiple_probes_use_files_and_early_exit_prevents_fault(self):
        def pod(restarted):
            return {'metadata': {'uid': 'same'}, 'status': {'containerStatuses': [
                {'name': 'active', 'containerID': 'new' if restarted else 'old', 'restartCount': int(restarted),
                 'state': {'running': {'startedAt': 'new' if restarted else 'old'}}},
                {'name': 'backup', 'containerID': 'standby', 'restartCount': 0,
                 'state': {'running': {'startedAt': 'standby'}}}]}}
        waiting = 'SMF HA backup waiting for local owner'
        def run(*args):
            if args[0] == 'exec': return '3 packets transmitted, 3 received'
            if args[1].startswith('ue'): return ''
            if args[-1] in ('standby', 'new'): return waiting
            return 'SMF HA owner ready: restored sessions=4\nSMF HA resumed existing PFCP association'
        for early, unavailable in ((False, False), (True, False), (False, True)):
            outputs = []
            def launch(*args, **kwargs):
                output = kwargs['stdout'];outputs.append(output)
                self.assertTrue(stat.S_ISREG(os.fstat(output.fileno()).st_mode))
                output.write('x' * 131072 + '\n')
                for i in range(1, 301): output.write('[%.1f] reply icmp_seq=%d\n' % (i / 10, i))
                output.write('300 packets transmitted, 300 received\n')
                process = SimpleNamespace(returncode=1 if early else None)
                process.poll = lambda: process.returncode
                process.wait = lambda timeout: setattr(process, 'returncode', 0)
                process.kill = lambda: setattr(process, 'returncode', -9)
                return process
            observe = Mock(return_value=({}, {}))
            if unavailable:
                observe.side_effect = [({}, {}), ({}, {}), RuntimeError('dirty checkpoint')]
            with patch.object(takeover, 'snapshot', side_effect=AssertionError('custom preflight ignored')), \
                 patch.object(takeover, 'pod', side_effect=[pod(False), pod(True)]), \
                 patch.object(takeover, 'run', side_effect=run), patch.object(takeover.time, 'sleep'), \
                 patch.object(takeover.subprocess, 'Popen', side_effect=launch), \
                 patch.object(takeover, 'kill_container') as kill, \
                 patch.object(takeover.smf.amf, 'session_refs', return_value={}), \
                 patch.object(takeover.smf.amf, 'counts', return_value={}), \
                 patch.object(takeover.smf, 'session_identity', return_value={}):
                if early:
                    with self.assertRaisesRegex(RuntimeError, 'no fault injected'):
                        takeover.phase('smf', 'active', ('ue','ue2','ue3','ue4'), preflight=observe)
                    kill.assert_not_called()
                else:
                    result = takeover.phase('smf', 'active', ('ue','ue2','ue3','ue4'), preflight=observe)
                    self.assertEqual(result['passed'], not unavailable)
                    self.assertEqual(len(result['traffic']), 4)
                    self.assertEqual(observe.call_count, 3)
                    if unavailable:
                        self.assertTrue(result['fault_injected'])
                        self.assertIn('dirty checkpoint', result['error'])
                        kill.assert_called_once()
                self.assertTrue(all(f.closed for f in outputs))

    def test_unexpected_signal_is_rejected_before_execution(self):
        with patch.object(takeover.subprocess, "run") as command:
            with self.assertRaisesRegex(ValueError, "unsupported"):
                takeover.kill_container({"containerID":"containerd://" + "a" * 64}, "SIGSTOP")
            command.assert_not_called()

    def test_normal_shutdown_uses_sigterm(self):
        with patch.object(takeover.subprocess, "run") as command:
            takeover.kill_container({"containerID":"containerd://" + "a" * 64}, "SIGTERM")
            self.assertEqual(command.call_args.args[0][-2:], ["SIGTERM", "a" * 64])

    def test_snapshot_requires_distinct_matching_ue_identities(self):
        amf = {"Ready": True, "UEs": [{"Data": {"Supi": name}, "Sessions": [{}]} for name in ("one", "two")]}
        smf = {"Sessions": [{"Fields": {"Identifier": name}} for name in ("one", "two")]}
        self.assertTrue(takeover.valid_snapshot(amf, smf, 2))
        smf["Sessions"][1]["Fields"]["Identifier"] = "one"
        self.assertFalse(takeover.valid_snapshot(amf, smf, 2))
        smf["Sessions"][1]["Fields"]["Identifier"] = "two"
        amf["UEs"][1]["Sessions"] = []
        self.assertFalse(takeover.valid_snapshot(amf, smf, 2))

    def test_subscription_leak_rejects_snapshot(self):
        amf = {"Ready": True, "UEs": [{"Data": {"Supi": "one"}, "Sessions": [{}]}]}
        smf = {"Sessions": [{"Fields": {"Identifier": "one", "SdmCounted": True}}],
               "UEs": {"one": {"PduSessionCount": 2}}}
        self.assertFalse(takeover.valid_snapshot(amf, smf, 1))
        smf["UEs"]["one"]["PduSessionCount"] = 1
        self.assertTrue(takeover.valid_snapshot(amf, smf, 1))
        smf["UEs"].clear()
        self.assertFalse(takeover.valid_snapshot(amf, smf, 1))

    def test_unsettled_state_does_not_inject_fault(self):
        with patch.object(takeover, "snapshot", side_effect=RuntimeError("unsettled")), \
                patch.object(takeover, "run") as run, patch.object(takeover.subprocess, "run") as kill:
            with self.assertRaisesRegex(RuntimeError, "unsettled"):
                takeover.phase("amf", "active")
            run.assert_not_called()
            kill.assert_not_called()

    def test_failed_traffic_does_not_inject_fault(self):
        with patch.object(takeover, "snapshot", return_value=({}, {})), \
                patch.object(takeover, "run", return_value="3 packets transmitted, 0 received"), \
                patch.object(takeover.subprocess, "run") as kill:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                takeover.phase("smf", "active")
            kill.assert_not_called()
