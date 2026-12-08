import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))
spec = importlib.util.spec_from_file_location("k8s_db", Path(__file__).parent / "k8s/db_failover.py")
db = importlib.util.module_from_spec(spec)
spec.loader.exec_module(db)


class K8SDBTest(unittest.TestCase):
    def test_unhealthy_baseline_never_pauses_database(self):
        with patch.object(db.t, "snapshot"), patch.object(db, "ping", return_value=False), \
                patch.object(db, "task") as task:
            with self.assertRaisesRegex(RuntimeError, "no fault injected"):
                db.measure({})
            task.assert_not_called()

    def test_paused_state_must_match_exact_container(self):
        with patch.object(db, "task", return_value="TASK PID STATUS\none 123 RUNNING\ntwo 456 PAUSED\n"):
            self.assertFalse(db.paused("one"))
            self.assertTrue(db.paused("two"))
            self.assertFalse(db.paused("missing"))
