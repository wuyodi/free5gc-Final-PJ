import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import db_replica
sys.path.pop(0)


class ReplicaConfigTest(unittest.TestCase):
    def test_all_database_consumers_use_replica_discovery_and_majority(self):
        for name in ("nrf", "udr", "pcf", "chf", "webui"):
            source = (db_replica.LAB / "config" / (name + "Cfg.yaml")).read_text()
            changed = db_replica.config_text(source)
            self.assertIn(db_replica.URI, changed)
            self.assertEqual(changed.replace(db_replica.URI, "mongodb://db:27017"), source)

    def test_unknown_or_ambiguous_config_is_rejected(self):
        for source in ("url: other", "mongodb://db:27017 mongodb://db:27017"):
            with self.assertRaises(ValueError):
                db_replica.config_text(source)
