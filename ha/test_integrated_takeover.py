from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import integrated_takeover as integrated
sys.path.pop(0)


class IntegratedTakeoverTest(unittest.TestCase):
    def test_failed_upf_stage_stops_later_faults(self):
        with patch.object(integrated.core.smf, "COMPOSE", []), \
                patch.object(integrated.core.smf.fault, "COMPOSE", []), \
                patch.object(integrated.database, "COMPOSE", []), \
                patch.object(integrated.database.replica, "COMPOSE", []), \
                patch.object(integrated.upf, "measure"), \
                patch.object(integrated.core, "measure") as core, \
                patch.object(integrated.database, "measure") as database:
            with self.assertRaisesRegex(RuntimeError, "remaining faults not injected"):
                integrated.measure({})
            core.assert_not_called()
            database.assert_not_called()
