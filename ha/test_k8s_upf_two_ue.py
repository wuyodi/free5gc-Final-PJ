from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / 'k8s'))
import upf_two_ue as u


class TwoUEUPFTest(unittest.TestCase):
    def test_unsettled_or_unknown_topology_never_injects_fault(self):
        with patch.object(u.t, 'snapshot', side_effect=RuntimeError('unsettled')), patch.object(u.t, 'kill_container') as kill:
            with self.assertRaisesRegex(RuntimeError, 'unsettled'): u.measure({})
            kill.assert_not_called()
        for names in ({}, {'UPF': {}, 'UPF2': {}}, {'unknown': {}}):
            with patch.object(u.t, 'snapshot', return_value=({}, {'UPFs': names})), patch.object(u.t, 'pod') as pod, patch.object(u.t, 'kill_container') as kill:
                with self.assertRaisesRegex(RuntimeError, 'one known UPF'): u.measure({})
                pod.assert_not_called()
                kill.assert_not_called()
