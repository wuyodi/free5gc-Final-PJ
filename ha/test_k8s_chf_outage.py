import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent/'k8s'))
import chf_outage as outage


class CHFOutageTest(unittest.TestCase):
    def test_usage_growth_requires_new_identity_and_positive_volume(self):
        reports = [{'UpfId':'private-upf', 'UrrId':1, 'URSEQN':0, 'TotalVolume':42}]
        cp = {'Sessions':[{'Fields':{'Ref':'surviving', 'UrrReports':reports}}]}
        first = outage.usage_summary(cp, 'released')
        self.assertNotIn('private', str(first))
        self.assertFalse(outage.usage_grew([first, first]))
        reports.append(dict(reports[0]))
        self.assertFalse(outage.usage_grew([first, outage.usage_summary(cp, 'released')]))
        reports[-1]['URSEQN'] = 1
        second = outage.usage_summary(cp, 'released')
        self.assertTrue(outage.usage_grew([first, second]))
        second['volume'] = first['volume']
        self.assertFalse(outage.usage_grew([first, second]))
        cp['Sessions'] = []
        with self.assertRaisesRegex(RuntimeError, 'one surviving'): outage.usage_summary(cp, 'released')

    def test_usage_probe_requires_handoff_before_reading_cluster(self):
        with patch.object(outage.session_soak, 'ready_snapshot') as snapshot:
            with self.assertRaisesRegex(ValueError, 'requires handoff'): outage.measure({}, startup_usage=True)
            snapshot.assert_not_called()

    def test_rule_is_limited_to_smf_chf_endpoint(self):
        rule = outage.rule('cndifp-chf-'+'a'*32)
        self.assertEqual(rule[:10], ['OUTPUT','-s','10.204.0.2','-d','10.204.0.16','-p','tcp','--dport','8000','-m'])
        self.assertEqual(rule[-4:], ['-j','REJECT','--reject-with','tcp-reset'])
        for bad in ('cndifp-chf-x', 'cndifp-n4-'+'a'*32, 'cndifp-chf-'+'a'*32+'; true'):
            with self.assertRaises(ValueError): outage.rule(bad)

    def test_requires_packet_rejection_and_cleanup_proof(self):
        self.assertEqual(outage.fault_proof('rejected_packets=3\nrule_removed=1\n'),3)
        for bad in ('', 'rejected_packets=0\nrule_removed=1\n', 'rejected_packets=3\n', 'rejected_packets=3\nrejected_packets=4\nrule_removed=1\n'):
            with self.assertRaises(RuntimeError): outage.fault_proof(bad)

    def test_summaries_hash_requests_without_exposing_payload(self):
        cp = {'Version':5,'Sessions':[], 'ChargingReleases':{'ref':{'Pending':{'Kind':2,'Body':{'invocationSequenceNumber':7,'subscriberIdentifier':'private'}}, 'Final':None}}}
        summary = outage.release_summary(cp,'ref')
        self.assertEqual(summary['sequence'],7)
        self.assertNotIn('private',str(summary))
        self.assertIsNone(outage.release_summary(cp,'absent'))
        altered = copy.deepcopy(cp)
        altered['ChargingReleases']['ref']['Pending']['Body']['invocationSequenceNumber']=8
        self.assertNotEqual(summary['pending_sha256'],outage.release_summary(altered,'ref')['pending_sha256'])
        cp['Sessions']=[{'Fields':{'Ref':'ref'}}]
        with self.assertRaisesRegex(RuntimeError,'overlaps'):outage.release_summary(cp,'ref')

    def test_v6_release_outbox_keeps_validation(self):
        cp = {'Version':6, 'Sessions':[], 'ChargingReleases':{'ref':{'Pending':{'Kind':2,'Body':{'invocationSequenceNumber':7}},'Final':None}}}
        self.assertEqual(outage.release_summary(cp, 'ref')['sequence'], 7)
        cp['ChargingReleases'] = None
        with self.assertRaises(RuntimeError): outage.release_summary(cp, 'ref')

    def test_pending_update_requires_final_request(self):
        cp = {'Version':5,'Sessions':[], 'ChargingReleases':{'ref':{'Pending':{'Kind':1,'Body':{'invocationSequenceNumber':7}}, 'Final':None}}}
        with self.assertRaisesRegex(RuntimeError,'unexpected'): outage.release_summary(cp,'ref')
        cp['ChargingReleases']['ref']['Final']={'Kind':2}
        self.assertTrue(outage.release_summary(cp,'ref')['ordered_final'])

    def test_handoff_requires_stable_outbox_and_pod_namespace(self):
        self.assertFalse(outage.handoff_ready([]))
        self.assertFalse(outage.handoff_ready([{'pending_sha256':'a'}]))
        self.assertFalse(outage.handoff_ready([{'pending_sha256':'a'},{'pending_sha256':'b'}]))
        self.assertTrue(outage.handoff_ready([{'pending_sha256':'a'},{'pending_sha256':'a'}]))
        def info(path): return {'Spec':{'linux':{'namespaces':[{'type':'network','path':path}]}}}
        self.assertEqual(outage.network_path(info('/proc/123/ns/net')),'/proc/123/ns/net')
        for bad in ('', '/tmp/net', '/proc/0/ns/net', '/proc/123/ns/net;true'):
            with self.assertRaises(RuntimeError): outage.network_path(info(bad))

    def test_wrong_version_prevents_fault_and_deregistration(self):
        with patch.object(outage.session_soak,'ready_snapshot',return_value=({}, {'Version':4})),patch.object(outage.subprocess,'Popen') as launch,patch.object(outage.t,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'no fault injected'):outage.measure({})
            launch.assert_not_called();run.assert_not_called()
