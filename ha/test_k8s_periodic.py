import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent/'k8s'))
import periodic_registration as periodic

class PeriodicTest(unittest.TestCase):
    def test_unsettled_checkpoint_never_changes_ue(self):
        with patch.object(periodic.t,'snapshot',side_effect=RuntimeError('unsettled')),patch.object(periodic.t,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'unsettled'):periodic.measure({})
            run.assert_not_called()

    def test_normal_timer_refused_before_reregistration(self):
        with patch.object(periodic.t,'snapshot',return_value=({},{})),patch.object(periodic.t,'run',return_value='  t3512Value: 3600') as run:
            with self.assertRaisesRegex(RuntimeError,'T3512=30'):periodic.measure({})
            self.assertEqual(run.call_count,1)
            self.assertIn('cat',run.call_args.args)

    def test_wake_counts_do_not_require_ping_timestamps(self):
        self.assertEqual(periodic.wake_packet_counts('10 packets transmitted, 9 received, 10% packet loss'),{'sent':10,'received':9,'lost':1})
        for invalid in ('', '10 packets transmitted, 11 received', '20 packets transmitted, 19 received'):
            with self.assertRaises(RuntimeError):periodic.wake_packet_counts(invalid)
