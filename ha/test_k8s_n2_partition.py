import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent/'k8s'))
import n2_partition as n2

HEADER='ASSOC SOCK STY SST ST HBKT ASSOC-ID TX_QUEUE RX_QUEUE UID INODE LPORT RPORT LADDRS <-> RADDRS HBINT INS OUTS'
ROW='0 0 2 1 3 0 59 0 0 0 123 38412 55094 10.204.0.18 <-> *10.204.0.19 30000 5 3'

class N2PartitionTest(unittest.TestCase):
    def test_association_identity_ignores_queues_but_keeps_socket(self):
        original=n2.associations(HEADER+'\n'+ROW)
        row=ROW.split();row[7]='200'
        self.assertEqual(original,n2.associations(HEADER+'\n'+' '.join(row)))
        row[10]='124'
        self.assertNotEqual(original,n2.associations(HEADER+'\n'+' '.join(row)))
        row[4]='0'
        with self.assertRaises(RuntimeError):n2.associations(HEADER+'\n'+' '.join(row))
        with self.assertRaises(RuntimeError):n2.associations('unknown')

    def test_unsettled_checkpoint_prevents_rule(self):
        with patch.object(n2.t,'snapshot',side_effect=RuntimeError('dirty')),patch.object(n2,'sctp_state') as state:
            with self.assertRaises(RuntimeError):n2.measure({})
            state.assert_not_called()

    def test_fault_trap_removes_exact_n2_rule(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fake=root/'iptables';log=root/'log'
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$N2_TEST_LOG"\n');fake.chmod(0o700)
            env=dict(os.environ,PATH=str(root)+os.pathsep+os.environ['PATH'],N2_TEST_LOG=str(log))
            tag='cndifp-n2-'+'a'*32
            script=n2.FAULT.replace('sleep 3','false')
            result=subprocess.run(['sh','-ec',script,'sh',tag,*n2.rule(tag)],env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            calls=log.read_text().splitlines()
            self.assertEqual(len(calls),2)
            self.assertEqual(calls[0].replace('-I INPUT','-D INPUT'),calls[1])
            self.assertIn('-p sctp --dport 38412',calls[0])
            with self.assertRaises(ValueError):n2.rule('invalid')
