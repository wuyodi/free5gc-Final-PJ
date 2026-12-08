import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import dn

class DNTest(unittest.TestCase):
    def test_adds_only_dn_without_mutating_existing_workloads(self):
        values={'workloads':{'ue':{'containers':[{'image':'local:test'}]}},'networks':{'upf':'10.204.0.8'}}
        result=dn.with_dn(values)
        self.assertNotIn('dn',values['workloads'])
        self.assertEqual(result['workloads']['ue'],values['workloads']['ue'])
        self.assertEqual(result['networks']['dn'],'10.204.0.60')
        with self.assertRaises(RuntimeError):dn.with_dn(result)
        values['networks']['other']='10.204.0.60'
        with self.assertRaises(RuntimeError):dn.with_dn(values)

    def test_never_probes_non_lab_address(self):
        with patch.object(dn.subprocess,'run') as run:
            with self.assertRaises(ValueError):dn.ping('192.0.2.1')
            run.assert_not_called()
