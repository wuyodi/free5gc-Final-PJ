from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import baseline_probe as b


class BaselineProbeTest(unittest.TestCase):
    def test_isolated_target_and_invalid_input_do_not_touch_default(self):
        with patch.object(b.t, 'K', list(b.t.K)), patch.object(b, 'GATEWAY', b.GATEWAY):
            original = list(b.t.K)
            for namespace, gateway in [('bad/name', '10.205.0.1'), ('free5gc-baseline', 'invalid')]:
                with self.assertRaises(ValueError): b.configure(namespace, gateway)
                self.assertEqual(b.t.K, original)
            b.configure('free5gc-baseline', '10.205.0.1')
            self.assertEqual(b.t.K[:-1], original[:-1])
            self.assertEqual(b.t.K[-1], 'free5gc-baseline')
            with patch.object(b.t, 'run', return_value='5 packets transmitted, 5 received') as run:
                self.assertTrue(b.final_ping('ue'))
                self.assertEqual(run.call_args.args[-1], '10.205.0.1')

    def test_packet_loss_is_a_result_but_kubectl_failure_is_an_error(self):
        loss = b.subprocess.CalledProcessError(1, ['ping'], output='5 packets transmitted, 0 received')
        with patch.object(b.t, 'run', side_effect=loss):
            self.assertFalse(b.final_ping('ue'))
        connection = b.subprocess.CalledProcessError(1, ['kubectl'], output='Unable to connect to the server')
        with patch.object(b.t, 'run', side_effect=connection):
            with self.assertRaises(b.subprocess.CalledProcessError):
                b.final_ping('ue')

    def test_session_rejects_missing_inactive_multiple_and_invalid(self):
        valid = 'PDU Session1: \n state: PS-ACTIVE\n address: 10.62.0.4\n'
        self.assertEqual(b.session(valid), {'id': 1, 'address': '10.62.0.4'})
        for text in ('', valid * 2, valid.replace('PS-ACTIVE', 'PS-INACTIVE'),
                     valid.replace('Session1', 'Session16'), valid.replace('10.62.0.4', '999.1.1.1')):
            with self.assertRaises((RuntimeError, ValueError)):
                b.session(text)

    def test_unrecovered_tail_has_no_bounded_gap(self):
        text = '[1.0] 64 bytes icmp_seq=1\n[1.1] 64 bytes icmp_seq=2\n300 packets transmitted, 2 received\n'
        result = b.traffic(text)
        self.assertEqual(result['received'], 2)
        self.assertFalse(result['reply_window_bounded'])
        self.assertIsNone(result['bounded_max_reply_gap_ms'])
        self.assertEqual(result['max_consecutive_missing_replies'], 298)

    def test_wrong_binary_never_injects_or_probes(self):
        pod = {'spec': {'containers': [{'name': 'active'}]}}
        with patch.object(b.t, 'pod', return_value=pod), patch.object(b.t, 'run', return_value='0' * 64), \
             patch.object(b.t, 'kill_container') as kill, patch.object(b.subprocess, 'Popen') as probe:
            with self.assertRaisesRegex(RuntimeError, 'binary differs'):
                b.measure({}, 'smf', '1' * 64, True)
            kill.assert_not_called()
            probe.assert_not_called()

    def test_unknown_target_never_reads_or_mutates_cluster(self):
        with patch.object(b.t, 'pod') as pod, patch.object(b.t, 'kill_container') as kill:
            with self.assertRaises(ValueError):
                b.measure({}, 'db', '1' * 64, True)
            pod.assert_not_called()
            kill.assert_not_called()
