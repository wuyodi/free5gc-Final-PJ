import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent/'k8s'))
import integrated
recovery=integrated.upf_recovery

class UPFRecoveryTest(unittest.TestCase):
    def test_stopped_standby_prevents_owner_fault(self):
        pod={'status':{'containerStatuses':[{'name':'active','state':{'waiting':{}}},{'name':'backup','state':{'running':{}}}]}}
        with patch.object(recovery.t,'snapshot',return_value=({},{})),patch.object(recovery.t,'run',return_value='3 packets transmitted, 3 received'),patch.object(recovery.t,'pod',return_value=pod),patch.object(recovery,'owner',return_value='backup'),patch.object(recovery.t,'kill_container') as kill,patch.object(recovery.subprocess,'Popen') as probe:
            with self.assertRaisesRegex(RuntimeError,'standby not running'):recovery.measure({})
            kill.assert_not_called()
            probe.assert_not_called()
