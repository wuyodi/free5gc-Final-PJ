import unittest, json
import probe, report, baseline


class Tests(unittest.TestCase):
    def test_session(self):
        self.assertEqual(
            probe.session("PDU Session1:\n state: PS-ACTIVE\n address: 10.60.0.1\n"),
            {"id": 1, "address": "10.60.0.1"},
        )

    def test_invalid_session(self):
        with self.assertRaises(ValueError):
            probe.session("PDU Session1:\n state: PS-INACTIVE\n address: 10.60.0.1\n")

    def test_bounded(self):
        s = "[100.0] 64 bytes icmp_seq=1 ttl=64 time=1 ms\n[100.2] 64 bytes icmp_seq=3 ttl=64 time=1 ms\n3 packets transmitted, 2 received"
        r = probe.parse_ping(s, 3, 100.1)
        self.assertTrue(r["reply_window_bounded"])
        self.assertEqual(r["max_reply_gap_ms"], 200.0)
        self.assertEqual(r["loss_percent"], 33.333)

    def test_unbounded(self):
        s = "[100.0] 64 bytes icmp_seq=1 ttl=64 time=1 ms\n300 packets transmitted, 1 received"
        r = probe.parse_ping(s, 300, 101)
        self.assertFalse(r["reply_window_bounded"])
        self.assertIsNone(r["max_reply_gap_ms"])

    def test_missing_summary(self):
        self.assertIsNone(probe.parse_ping("error")["sent"])

    def test_plan(self):
        rows = report.plan(5)
        self.assertEqual(len(rows), 60)
        self.assertEqual(len(set(r["run_id"] for r in rows)), 60)
        self.assertNotEqual(rows[0]["variant"], rows[12]["variant"])

    def test_missing_ab(self):
        self.assertTrue(report.verify_design([], 5))

    def test_groups_include_failures(self):
        r = {
            "target": "smf",
            "fault": "container",
            "variant": "baseline",
            "completed": True,
            "passed": False,
            "traffic": {
                "ue": {"sent": 300, "received": 20, "reply_window_bounded": False}
            },
        }
        g = report.groups([r])[0]
        self.assertEqual(g["completed"], 1)
        self.assertEqual(g["passed"], 0)
        self.assertEqual(g["unbounded"], 1)
        self.assertIsNone(g["bounded_gap_max_ms"])

    def test_db_summary(self):
        d = {
            "expected_rounds": 2,
            "passed": True,
            "rounds": [
                {
                    "passed": True,
                    "all_members_restored": True,
                    "observed_write_recovery_ms": 1000,
                },
                {
                    "passed": True,
                    "all_members_restored": True,
                    "observed_write_recovery_ms": 3000,
                },
            ],
        }
        self.assertIsNone(report.db_summary(d)["median_ms"])
        self.assertFalse(report.db_summary(d)["all_passed"])

    def test_db_incomplete(self):
        self.assertFalse(
            report.db_summary({"expected_rounds": 5, "rounds": []})["all_passed"]
        )

    def test_envmap(self):
        self.assertEqual(baseline.envmap(["X=Y", "Z=1"]), {"X": "Y", "Z": "1"})

    def test_endpoint(self):
        p = {
            "metadata": {
                "annotations": {
                    "k8s.v1.cni.cncf.io/network-status": json.dumps(
                        [
                            {"default": True, "ips": ["172.1.0.1"]},
                            {"ips": ["10.204.0.18"]},
                        ]
                    )
                }
            }
        }
        self.assertEqual(probe.ips(p), ["10.204.0.18"])

    def test_full_plan_provenance(self):
        rows = report.plan(1)
        for i, r in enumerate(rows):
            r.update(
                completed=True,
                passed=True,
                provenance={
                    "variant": r["variant"],
                    "lab_uid": str(i),
                    "project_commit": "p",
                    "runtime_image_ids": {"a": "b"},
                    "kernel": "k",
                    "gtp5g": "g",
                    "go": "go",
                    "cpu_count": 4,
                    "memory_bytes": 10,
                    "nf_commits": {"a": r["variant"]},
                    "binary_sha256": {"a": r["variant"]},
                    "upstream_superproject": "u",
                },
            )
        self.assertTrue(report.verify_design(rows, 1))
        rows[0]["provenance"]["cpu_count"] = 8
        self.assertIn(
            "Environment mismatch or missing: cpu_count", report.verify_design(rows, 1)
        )


if __name__ == "__main__":
    unittest.main()
