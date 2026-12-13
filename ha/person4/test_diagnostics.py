import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import lab, probe, report, suite


class Diagnostics(unittest.TestCase):
    def test_ue2_absent(self):
        ue = {"id": 1, "address": "10.60.0.1"}
        with patch.object(probe, "current_session", side_effect=[ue, ValueError()]):
            self.assertEqual(probe.final_sessions({"ue": ue}), (True, False))

    def test_ue1_missing(self):
        with patch.object(probe, "current_session", side_effect=[ValueError(), {"id": 1}]):
            self.assertEqual(probe.final_sessions({"ue": {"id": 1}}), (False, True))

    def test_staged_gateway_only(self):
        with tempfile.TemporaryDirectory() as root:
            cfg = Path(root) / "files/3/chfCfg.yaml"
            cfg.parent.mkdir(parents=True)
            text = (lab.LAB / "config/chfCfg.yaml").read_text()
            cfg.write_text(text)
            lab.disable_staged_ftp(Path(root))
            self.assertEqual(cfg.read_text().replace("cgf:\n    enable: false", "cgf:\n    enable: true"), text)
            with self.assertRaises(RuntimeError):
                lab.disable_staged_ftp(Path(root))

    def test_control_scope(self):
        rows = suite.cases("smf-control", 1)
        self.assertEqual([(r["target"], r["variant"], r["fault"]) for r in rows],
                         [("smf", "baseline", "none"), ("smf", "ha", "none")])
        self.assertEqual(len(suite.cases("ab", 5)), 60)
        self.assertEqual(len(suite.cases("pod", 5)), 4)

    def test_partial_report(self):
        rows = report.plan(1)[:2]
        for i, row in enumerate(rows):
            row.update(started=f"2026-12-12T12:00:0{i}", provenance={"diagnostic_no_ftp": True})
        errors = report.verify_design(rows, 1)
        self.assertTrue(any("Diagnostic" in e for e in errors))
        self.assertTrue(any("Missing or duplicate" in e for e in errors))
        self.assertFalse(any("alternating" in e for e in errors))
        rows[0]["started"] = "2026-12-12T12:01:00"
        self.assertTrue(any("alternating" in e for e in report.verify_design(rows, 1)))

    def test_fixed_bridge_addresses(self):
        import json
        import subprocess
        import shutil
        helm = lab.K8 / "tools/helm"
        if not helm.exists() and not shutil.which("helm"):
            self.skipTest("Helm unavailable")
        rendered = subprocess.check_output([
            str(helm) if helm.exists() else "helm", "template", "test", str(lab.K8 / "chart")
        ], text=True)
        found = {}
        for doc in rendered.split("---\n"):
            if "kind: NetworkAttachmentDefinition" not in doc:
                continue
            config = json.loads(doc.split("config: |", 1)[1])
            if "args" in config:
                found[config["ipam"]["rangeStart"]] = config["args"]["cni"]["mac"]
        self.assertEqual(found, {f"10.204.0.{i}": f"02:00:0a:cc:00:{i:02x}" for i in (8, 9, 19)})

    def test_ftp_control_is_separate(self):
        rows = suite.cases("ftp-control", 1)
        self.assertEqual([r["variant"] for r in rows], ["baseline", "ha"])
        self.assertTrue(all(r["fault"] == "none" and r["target"] == "smf" for r in rows))
        for row in rows:
            row["provenance"] = {"ftp_control": True}
        self.assertTrue(any("Diagnostic CHF" in e for e in report.verify_design(rows, 1)))

    def test_exports_required_for_each_ue(self):
        first, second = ["SendCDR success: " + imsi + "\n" for imsi in probe.UES.values()]
        self.assertFalse(suite.ftp_evidence(first * 5)["passed"])
        self.assertTrue(suite.ftp_evidence(first + second)["passed"])
        for error in ("| 503 |", "CGF Not enable", "List entries error"):
            self.assertFalse(suite.ftp_evidence(first + second + error)["passed"])

    def test_diagnostics_excluded_from_report_totals(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            row = dict(round=1, target="smf", fault="none", variant="baseline",
                       provenance={"ftp_control": True})
            (root / "result.json").write_text(json.dumps(row))
            report.generate(lab.argparse.Namespace(input=root, output=root / "report", rounds=5))
            state = json.loads((root / "report/status.json").read_text())
            self.assertEqual(state["measurement_results"], 0)
            self.assertEqual(len(state["diagnostics"]), 1)
            self.assertFalse(state["ab_complete"])
