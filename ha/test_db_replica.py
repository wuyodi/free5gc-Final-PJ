import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent / "lab"))
import db_replica
sys.path.pop(0)


class ReplicaConfigTest(unittest.TestCase):
    def test_fresh_replica_set_uses_lab_timings_and_three_data_members(self):
        with patch.object(db_replica, "mongo", side_effect=["", "true"]) as mongo:
            db_replica.initialize()
        script = mongo.call_args_list[0].args[1]
        self.assertIn("if(s.code===94){assert.commandWorked(rs.initiate(", script)
        self.assertNotIn("rs.reconfig", script)
        cfg, _ = json.JSONDecoder().raw_decode(script.split("rs.initiate(", 1)[1])
        self.assertEqual(cfg["_id"], "cndifp")
        self.assertEqual(cfg["members"], [
            {"_id": i, "host": host} for i, host in enumerate(db_replica.MEMBERS)
        ])
        self.assertEqual(cfg["settings"], {
            "electionTimeoutMillis": 2500,
            "catchUpTimeoutMillis": 500,
            "heartbeatIntervalMillis": 500,
            "heartbeatTimeoutSecs": 10,
        })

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
