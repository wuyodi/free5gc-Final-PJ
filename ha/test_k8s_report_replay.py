import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parent/'k8s'))
import report_replay as replay

class ReportReplayTest(unittest.TestCase):
    def test_checkpoint_hash_uses_exact_payload_bytes(self):
        raw = '{ "Version": 4, "note": "\\u003cprivate\\u003e" }'
        envelope = '{"Payload":' + raw + ',"SHA256":"' + hashlib.sha256(raw.encode()).hexdigest() + '"}'
        with patch.object(replay.subprocess,'check_output',return_value=envelope):
            self.assertEqual(replay.checkpoint()['Version'],4)
        damaged=json.loads(envelope);damaged['SHA256']='invalid'
        with patch.object(replay.subprocess,'check_output',return_value=json.dumps(damaged)):
            with self.assertRaisesRegex(RuntimeError,'checksum'):replay.checkpoint()

    def test_v5_v6_require_release_outbox_and_future_versions_are_rejected(self):
        for payload, valid in [({'Version':5,'ChargingReleases':{}}, True), ({'Version':5}, False), ({'Version':5,'ChargingReleases':None}, False), ({'Version':6,'ChargingReleases':{}}, True), ({'Version':6}, False), ({'Version':7,'ChargingReleases':{}}, False)]:
            raw = json.dumps(payload)
            envelope = '{"Payload":'+raw+',"SHA256":"'+hashlib.sha256(raw.encode()).hexdigest()+'"}'
            with patch.object(replay.subprocess,'check_output',return_value=envelope):
                if valid: self.assertEqual(replay.checkpoint(),payload)
                else:
                    with self.assertRaises(RuntimeError): replay.checkpoint()

    def test_go_nanosecond_expiry(self):
        expected = replay.datetime.datetime(2026,12,8,9,27,51,603094,tzinfo=replay.datetime.timezone.utc)
        self.assertEqual(replay.timestamp('2026-12-08T09:27:51.603094429Z'), expected)
        self.assertEqual(replay.timestamp('2026-12-08T09:27:51.603094429+00:00'), expected)
        with self.assertRaises(ValueError): replay.timestamp('2026-12-08T09:27:51')

    def test_wrong_version_prevents_any_owner_stop(self):
        with patch.object(replay.soak,'ready_snapshot',return_value=({}, {'Version':3})),patch.object(replay.t,'kill_container') as kill:
            with self.assertRaises(AssertionError):replay.measure({},Path('/unused'))
            kill.assert_not_called()

if __name__=='__main__':unittest.main()

class ResponseLossProofTest(unittest.TestCase):
    def test_loss_requires_packet_counter_timeout_and_removed_rule(self):
        response = '{"response_timeout":true,"request_sha256":"test"}\n'
        valid = response + 'dropped_packets=1\nrule_removed=1\n'
        self.assertTrue(replay.loss_output(valid)['response_timeout'])
        for invalid in [response, valid.replace('=1','=0'), valid.replace('true','false'), valid.replace('rule_removed=1',''), valid+response]:
            with self.assertRaises(RuntimeError): replay.loss_output(invalid)
