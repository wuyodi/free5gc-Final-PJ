import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import n4_partition as n4

class N4PartitionTest(unittest.TestCase):
    def test_invalid_rule_is_rejected(self):
        for tag, ip in [('bad', '10.204.0.9'), ('cndifp-n4-'+'a'*32, '127.0.0.1')]:
            with self.assertRaises(ValueError): n4.rule(tag, ip)
        rule = n4.rule('cndifp-n4-'+'a'*32, '10.204.0.9')
        self.assertIn('8805', rule)
        self.assertNotIn('2152', rule)

    def test_unsettled_checkpoint_never_enters_namespace(self):
        with patch.object(n4.t, 'snapshot', side_effect=RuntimeError('dirty')), patch.object(n4, 'namespace') as ns:
            with self.assertRaisesRegex(RuntimeError, 'dirty'): n4.measure({})
            ns.assert_not_called()

    def test_node_script_removes_rule_when_interrupted(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); log=root/'calls'
            fake=root/'iptables'
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$N4_TEST_LOG"\n')
            fake.chmod(0o700)
            env=dict(os.environ,PATH=str(root)+os.pathsep+os.environ['PATH'],N4_TEST_LOG=str(log))
            tag='cndifp-n4-'+'a'*32
            # Simulate an error after insertion; the EXIT trap must delete exactly this rule.
            script=n4.FAULT.replace('sleep 2', 'false')
            result=subprocess.run(['sh','-ec',script,'sh',tag,*n4.rule(tag,'10.204.0.9')],env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            calls=log.read_text().splitlines()
            self.assertEqual(len(calls),2)
            self.assertIn('-I INPUT',calls[0]); self.assertIn('-D INPUT',calls[1])
            self.assertEqual(calls[0].replace('-I INPUT','-D INPUT'),calls[1])

    def test_data_plane_rules_exclude_pfcp(self):
        n3=n4.rule('cndifp-n3-'+'a'*32,'10.204.0.9','n3')
        self.assertEqual(n3[0],'INPUT')
        self.assertIn('10.204.0.50',n3)
        self.assertIn('2152',n3)
        self.assertNotIn('8805',n3)
        n6=n4.rule('cndifp-n6-'+'a'*32,'10.204.0.9','n6')
        self.assertEqual(n6[0],'FORWARD')
        self.assertIn('upfgtp',n6)
        self.assertIn('10.62.0.0/16',n6)
        self.assertIn('10.204.0.1',n6)
        self.assertNotIn('10.204.0.2',n6)
        with self.assertRaises(ValueError):n4.rule('cndifp-n3-'+'a'*32,'10.204.0.9','n6')

    def test_unknown_plane_never_reads_or_changes_lab(self):
        with patch.object(n4.t,'snapshot') as snapshot:
            with self.assertRaises(ValueError):n4.measure({},'unknown')
            snapshot.assert_not_called()
