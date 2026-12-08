from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import session_soak as s


class SessionSoakTest(unittest.TestCase):
    def test_transient_dirty_retries_but_transport_failure_propagates(self):
        dirty = s.subprocess.CalledProcessError(1, ['kubectl', 'sh', '-c', 'test ! -e /ha-smf/dirty'])
        with patch.object(s.t, 'snapshot', side_effect=[dirty, ('amf', 'smf')]), patch.object(s.time, 'sleep'):
            self.assertEqual(s.ready_snapshot(), ('amf', 'smf'))
        broken = s.subprocess.CalledProcessError(1, ['kubectl', 'get', 'pod'])
        with patch.object(s.t, 'snapshot', side_effect=broken), patch.object(s.time, 'sleep') as sleep:
            with self.assertRaises(s.subprocess.CalledProcessError): s.ready_snapshot()
            sleep.assert_not_called()

    def test_persistent_dirty_times_out_without_releasing(self):
        dirty = s.subprocess.CalledProcessError(1, ['kubectl', 'sh', '-c', 'test ! -e /ha/dirty'])
        with patch.object(s.t, 'snapshot', side_effect=dirty), \
             patch.object(s.time, 'monotonic', side_effect=[0, 6]), patch.object(s.t, 'release_check') as release:
            with self.assertRaisesRegex(RuntimeError, 'stayed dirty'):
                s.ready_snapshot()
            release.assert_not_called()

    def test_invalid_duration_never_touches_cluster(self):
        with patch.object(s, 'sample') as sample:
            for cycles, interval in ((0, 30), (2, 0), (2, 9)):
                with self.assertRaises(ValueError):
                    s.measure({}, cycles, interval)
            sample.assert_not_called()

    def test_failed_baseline_never_releases(self):
        with patch.object(s, 'sample', return_value={}), patch.object(s, 'containers', return_value={}), \
             patch.object(s.probe, 'final_ping', return_value=False), patch.object(s.t, 'release_check') as release:
            with self.assertRaisesRegex(RuntimeError, 'initial traffic failed'):
                s.measure({})
            release.assert_not_called()

    def test_scheduled_cycles_and_failed_release_stops_further_mutation(self):
        for succeeds in (True, False):
            now = [0.0]
            class Process:
                returncode = None
                def poll(self): return self.returncode
                def kill(self): self.returncode = -9
                def wait(self, timeout):
                    now[0] = max(now[0], 20)
                    self.returncode = 0
            def launch(*args, **kwargs):
                kwargs['stdout'].write('[1.0] reply icmp_seq=1\n[1.1] reply icmp_seq=2\n2 packets transmitted, 2 received\n')
                kwargs['stdout'].flush()
                return Process()
            def logs(*args):
                return ('Sending PDU Session Establishment Request\n' * 2) if args[1] == 'ue2-0' else ''
            with patch.object(s, 'sample', return_value={'amf_ready': True}), patch.object(s, 'containers', return_value={}), \
                 patch.object(s.probe, 'final_ping', return_value=True), patch.object(s.t, 'run', side_effect=logs), \
                 patch.object(s.t, 'release_check', return_value={'passed': succeeds}) as release, \
                 patch.object(s.time, 'monotonic', side_effect=lambda: now[0]), \
                 patch.object(s.time, 'sleep', side_effect=lambda n: now.__setitem__(0, now[0] + n)), \
                 patch.object(s.subprocess, 'Popen', side_effect=launch):
                result = {}
                if succeeds:
                    s.measure(result, 2, 10)
                    self.assertTrue(result['functional_passed'])
                    self.assertEqual(release.call_count, 2)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'no further release'):
                        s.measure(result, 2, 10)
                    self.assertEqual(release.call_count, 1)
                    self.assertEqual(len(result['cycles']), 1)
                    self.assertIn('continuous_ue1', result)
