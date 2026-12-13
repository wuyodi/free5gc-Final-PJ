import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import lab, probe, report, suite


class Safety(unittest.TestCase):
    def test_poll_after_missing_pod(self):
        replies = iter([None, {"uid": "replacement"}])
        with patch.object(probe.time, "sleep") as sleep:
            self.assertEqual(probe.wait_until(lambda: next(replies)), {"uid": "replacement"})
            sleep.assert_called_once()

    def test_wrong_node(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(
            lab,
            "kub",
            return_value=json.dumps(
                {"items": [{"metadata": {"name": "cndifp-ha-control-plane"}}]}
            ),
        ):
            with self.assertRaises(RuntimeError):
                lab.lab_ready()

    def test_changed_owner_no_delete(self):
        with patch.object(
            lab, "owned", return_value={"lab_uid": "other"}
        ), patch.object(lab, "run") as run:
            with self.assertRaises(RuntimeError):
                suite.recycle({"lab_uid": "mine"})
            run.assert_not_called()

    def test_unpinned_image(self):
        with self.assertRaises(RuntimeError):
            lab.inspect_images(["mongo:latest"])

    def test_terminating_pod(self):
        p = {
            "metadata": {},
            "status": {
                "conditions": [{"type": "Ready", "status": "True"}],
                "containerStatuses": [
                    {"name": "active", "containerID": "id", "ready": True}
                ],
            },
            "spec": {"containers": [{"name": "active"}]},
        }
        self.assertTrue(probe.ready(p))
        p["metadata"]["deletionTimestamp"] = "now"
        self.assertFalse(probe.ready(p))

    def test_last_reply_missing_and_pre_fault_missing(self):
        ping = "[100.0] icmp_seq=1 time=1\n[100.1] icmp_seq=2 time=1\n3 packets transmitted, 2 received"
        self.assertIsNone(probe.parse_ping(ping, 3, 100.05)["max_reply_gap_ms"])
        self.assertIsNone(
            probe.parse_ping(ping.replace("seq=2", "seq=3"), 3, 99)["max_reply_gap_ms"]
        )
        self.assertFalse(
            probe.parse_ping(ping.replace("2 received", "3 received"), 3)["valid"]
        )
        self.assertFalse(probe.parse_ping(ping.replace("seq=2", "seq=1"), 3)["valid"])

    def test_real_diagnostic_cannot_count_as_ue(self):
        data = json.loads((lab.HERE / "evidence/docker-db-02/db-only.json").read_text())
        self.assertTrue(report.db_summary(data, False)["all_passed"])
        self.assertFalse(report.db_summary(data)["all_passed"])
        for row in data["rounds"]:
            row.update(
                ue_before="first",
                ue_after="replacement",
                fresh_ue_ping=True,
                existing_session_ping=True,
                unplanned_registration=0,
                unplanned_session_establishment=0,
            )
        self.assertTrue(report.db_summary(data)["all_passed"])
        data["rounds"][1] = data["rounds"][0]
        self.assertFalse(report.db_summary(data)["all_passed"])
        data["rounds"][0]["client_probes"] = []
        self.assertFalse(report.db_valid(data["rounds"][0]))

    def test_missing_or_victim_primary(self):
        sys.path.insert(0, str(lab.K8))
        import db_failover

        row = dict(ok=True, read_back=True, written=10, at=11)
        for name in (None, "db:27017", "foreign:27017"):
            self.assertFalse(db_failover.recovered(dict(row, primary=name), "db", 5))
        self.assertTrue(db_failover.recovered(dict(row, primary="db2:27017"), "db", 5))

    def test_transient_resume_error(self):
        sys.path.insert(0, str(lab.K8))
        import db_failover as db

        with patch.object(
            db, "paused", side_effect=[db.subprocess.TimeoutExpired("ctr", 1), True]
        ), patch.object(
            db, "task", side_effect=["", "id test RUNNING"]
        ) as task, patch.object(
            db.time, "sleep"
        ):
            db.resume_task("id")
            self.assertEqual(task.call_args_list[0].args, ("resume", "id"))

    def test_full_design_and_invalid_variants(self):
        rows = report.plan(1)
        for i, r in enumerate(rows):
            ha = r["variant"] == "ha"
            hashes = {n: ("a" if ha else "b") * 64 for n in lab.NF}
            prov = dict(
                variant=r["variant"],
                lab_uid=str(i), node_uid=f"node-{i}", docker_node=f"docker-{i}",
                project_commit="7" * 40,
                runtime_image_ids={"sha256:" + "a" * 64: "sha256:" + "a" * 64},
                kernel="k",
                gtp5g="g",
                go="go",
                cpu_count=4,
                memory_bytes=10,
                nf_commits={n: "1" * 40 for n in lab.NF},
                binary_sha256=hashes,
                upstream_superproject="f" * 40,
                relay_sha256="d" * 64,
                chf_patch_sha256="a" * 64,
                os="Ubuntu",
                tools_sha256={"helm": "b" * 64},
                config_sha256={"x": "e" * 64},
                kind_sha256="3" * 64,
                multus_sha256="4" * 64,
                payload_sha256="1" * 64,
            )
            fault = r["fault"] == "container"
            live = {
                n: {
                    s: h
                    for s in (
                        ["active", "backup"]
                        if ha and n in report.TARGETS
                        else ["active"]
                    )
                }
                for n, h in hashes.items()
            }
            r.update(
                endpoint_passed=True,
                sessions_preserved=True,
                peer_containers_preserved=True,
                other_session_preserved=True,
                final_ping={"ue": True, "ue2": True},
                release={"command_received": True, "replacement_established": True},
                provenance=prov,
                completed=True,
                passed=not fault,
                service_passed=not fault,
                unexpected_events={ue: {"registration": 0} for ue in ("ue", "ue2")},
                started=f"2026-01-01T00:00:{i:02}+00:00",
                fault_injected=fault,
                container_before="a",
                container_after="b" if fault else "a",
                live_binary_hashes=live,
                scheduling={"max_sample_gap_ms": 30},
                traffic={
                    u: dict(
                        valid=True,
                        sent=300,
                        received=0 if fault else 300,
                        loss_percent=100 if fault else 0,
                        reply_window_bounded=not fault,
                        max_reply_gap_ms=None if fault else 125,
                    )
                    for u in ("ue", "ue2")
                },
            )
        self.assertEqual(report.verify_design(rows, 1), [])
        for field in ("node_uid", "docker_node"):
            with self.subTest(field=field), patch.dict(rows[1]["provenance"], {field: rows[0]["provenance"][field]}):
                self.assertTrue(report.verify_design(rows, 1))
        for changes in ({"service_passed": False}, {"passed": "false"},
                        {"replacement_session_active": False}, {"unexpected_events": None},
                        {"unexpected_events": {"ue": {"registration": 1}, "ue2": {"registration": 0}}}):
            with self.subTest(changes=changes), patch.dict(rows[0], changes):
                self.assertFalse(report.observation(rows[0]))
        modified = json.loads(json.dumps(rows))
        for row in modified:
            row["provenance"].update(patched_ab=True, ftp_control=True,
                original_chf_sha256="0"*64, patched_cgf_source_sha256="1"*64,
                staged_chf_sha256="2"*64)
        self.assertFalse(report.verify_design(modified, 1, patched=True))
        self.assertTrue(report.verify_design(modified, 1))
        modified[0]["provenance"].pop("patched_ab")
        self.assertTrue(report.verify_design(modified, 1, patched=True))
        self.assertTrue(report.verify_design(rows + [rows[0]], 1))
        rows[1]["provenance"]["lab_uid"] = "0"
        self.assertTrue(report.verify_design(rows, 1))
        rows[1]["provenance"]["lab_uid"] = "1"
        rows[2]["fault_injected"] = False
        self.assertFalse(report.observation(rows[2]))
        rows[2]["fault_injected"] = True
        del rows[2]["traffic"]["ue2"]
        self.assertFalse(report.observation(rows[2]))
        rows[0]["provenance"]["variant"] = "ha"
        self.assertFalse(report.observation(rows[0]))

    def test_corrupt_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "result.json").write_text("{")
            report.generate(
                lab.argparse.Namespace(input=root, output=root / "report", rounds=5)
            )
            self.assertIn(
                "Unreadable evidence", (root / "report/status.json").read_text()
            )

    def test_ftp_control_needs_two_ues_and_no_errors(self):
        good = dict(passed=True, exports_by_ue={"ue": 1, "ue2": 2},
                    successful_exports=3, http_503=0, transfer_errors=0)
        self.assertTrue(report.valid_ftp_control(good))
        for changes in (dict(exports_by_ue={"ue": 3}), dict(exports_by_ue={"ue": 3, "ue2": 0}),
                        dict(http_503=1), dict(transfer_errors=1), dict(successful_exports=2)):
            self.assertFalse(report.valid_ftp_control({**good, **changes}))
