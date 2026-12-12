import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
from demo_summary import summarize


class DemoSummaryTest(unittest.TestCase):
    def test_known_and_unknown_loss_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'summary.json').write_text(json.dumps({'passed': False, 'planned_rounds': 5,
                'rounds': [{'round': 1, 'passed': False}]}))
            run = root / 'round-1'
            run.mkdir()
            (run / 'upf_two_ue.json').write_text(json.dumps({'passed': False, 'traffic': {
                'ue': {'sent': 300, 'received': 299, 'max_observed_reply_gap_ms': 200},
                'ue2': {'all_received': False, 'max_observed_reply_gap_ms': 400}}}))
            result = summarize(root)
            upf = result['stages']['upf']
            self.assertEqual(upf['ue_samples'], 2)
            self.assertEqual(upf['known_packet_samples'], 1)
            self.assertAlmostEqual(upf['known_samples_loss_percent'], 100 / 300)
            self.assertEqual(upf['worst_reply_gap_ms'], 400)
            self.assertIsNone(result['samples'][1]['sent'])
            self.assertFalse(result['all_planned_rounds_passed'])
            self.assertEqual(result['observed_round_success_percent'], 0)

    def test_exact_probe_success_and_unrun_rounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'summary.json').write_text(json.dumps({'passed': False, 'planned_rounds': 5,
                'rounds': [{'round': 1, 'passed': True}]}))
            run = root / 'round-1'
            run.mkdir()
            (run / 'planned.json').write_text(json.dumps({'amf': {'passed': True, 'traffic': {
                'ue': {'all_received': True, 'max_observed_reply_gap_ms': 123}}}}))
            result = summarize(root)
            self.assertEqual(result['stages']['amf']['received'], 300)
            self.assertEqual(result['stages']['amf']['known_samples_loss_percent'], 0)
            self.assertEqual(result['observed_round_success_percent'], 100)
            self.assertFalse(result['all_planned_rounds_passed'])
            self.assertIsNone(result['stages']['relay']['known_samples_loss_percent'])
