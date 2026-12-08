import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import idle_takeover as idle

class IdleTakeoverTest(unittest.TestCase):
    def test_maps_amf_identity_instead_of_assuming_ue_number(self):
        text = '- ue-id: 9\n  ran-ngap-id: 17\n  amf-ngap-id: 2\n- ue-id: 2\n  ran-ngap-id: 1\n  amf-ngap-id: 8\n'
        self.assertEqual(idle.gnb_ue_id(text, 2), '9')
        with self.assertRaises(RuntimeError):
            idle.gnb_ue_id(text, 99)
        with self.assertRaises(RuntimeError):
            idle.gnb_ue_id(text + text, 2)

    def test_go_nanosecond_deadline(self):
        parsed = idle.deadline_time('2026-12-07T22:00:49.428016916Z')
        self.assertEqual(parsed.microsecond, 428016)
        self.assertEqual(parsed.utcoffset().total_seconds(), 0)

    def test_unsettled_baseline_never_releases_or_kills(self):
        with patch.object(idle.t, 'snapshot', side_effect=RuntimeError('unsettled')), patch.object(idle.t, 'run') as run, patch.object(idle.t, 'kill_container') as kill:
            with self.assertRaises(RuntimeError):
                idle.measure({})
            run.assert_not_called()
            kill.assert_not_called()

    def test_unknown_nf_never_reads_or_changes_lab(self):
        with patch.object(idle.t, 'snapshot') as snapshot:
            with self.assertRaises(ValueError):
                idle.measure({}, 'upf')
            snapshot.assert_not_called()

    def test_unsettled_smf_never_injects(self):
        with patch.object(idle.t, 'snapshot', side_effect=RuntimeError('unsettled')), patch.object(idle.t, 'kill_container') as kill:
            with self.assertRaises(RuntimeError):
                idle.measure({}, 'smf')
            kill.assert_not_called()

    def test_invalid_wake_never_reads_lab(self):
        with patch.object(idle.t, 'snapshot') as snapshot:
            with self.assertRaises(ValueError):
                idle.measure({}, wake='invalid')
            snapshot.assert_not_called()
