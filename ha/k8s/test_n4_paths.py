"""Run with python3 -m unittest discover -s ha/k8s -p test_n4_paths.py."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml
import n4_paths

HERE = Path(__file__).resolve().parent
HELM = shutil.which("helm") or HERE / "tools/helm"


class PathsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name)
        files = self.target / "files"
        files.mkdir()
        specs = {"ue": {"containers": [{"name": "active", "image": "lab/ue"}]}}
        self.values = {"workloads": specs}
        for nf in ("smf", "upf"):
            text = (HERE.parent / "lab/config" / f"{nf}Cfg.yaml").read_text()
            if nf == "smf":
                text = text.replace("  pfcp:", "  pfcp:\n    heartbeatInterval: 200ms #")
            (files / nf).write_text(text)
            config = f"/opt/cndifp/releases/{self.target.name}/files/{nf}"
            mount = {"name": "config", "mountPath": f"/free5gc/config/{nf}cfg.yaml"}
            specs[nf] = {
                "volumes": [{"name": "config", "hostPath": {"path": config}}],
                "containers": [{"name": slot, "image": "lab/" + nf, "volumeMounts": [mount]}
                               for slot in ("active", "backup")],
            }

    def render(self, version="1.35.0", error=None):
        result = subprocess.run([HELM, "template", "lab", HERE / "chart", "--kube-version", version,
                                 "-f", "-"], input=json.dumps(self.values), text=True, capture_output=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return {doc["metadata"]["name"]: doc["spec"] for doc in yaml.safe_load_all(result.stdout) if doc
                and (doc["kind"] == "StatefulSet" or "-n4-" in doc["metadata"]["name"])}

    def test_default_unchanged(self):
        specs = self.render()
        self.assertNotIn("smf-n4-a", specs)
        for nf, original in self.values["workloads"].items():
            self.assertEqual(specs[nf]["template"]["spec"], original)

    def test_two_paths_only_for_smf_upf(self):
        n4_paths.configure(self.values, self.target)
        specs = self.render()
        self.assertEqual(specs["ue"]["template"]["spec"], self.values["workloads"]["ue"])
        for nf, suffix in (("smf", 2), ("upf", 8)):
            for path, subnet in (("a", 202), ("b", 203)):
                cni = json.loads(specs[f"{nf}-n4-{path}"]["config"])
                self.assertEqual(cni["bridge"], "ha-n4-" + path)
                self.assertEqual(cni["ipam"]["rangeStart"], f"10.{subnet}.0.{suffix}")
                self.assertEqual(cni["ipam"]["rangeEnd"], cni["ipam"]["rangeStart"])
            pod = specs[nf]["template"]
            self.assertEqual(pod["metadata"]["annotations"]["k8s.v1.cni.cncf.io/networks"],
                             f"{nf}@net1,{nf}-n4-a@net2,{nf}-n4-b@net3")
            self.assertEqual([c["name"] for c in pod["spec"]["containers"]], ["active", "backup"])
            init, agent = pod["spec"]["initContainers"]
            self.assertEqual(agent["restartPolicy"], "Always")
            self.assertEqual(init["args"][2], f"10.206.0.{suffix}")
            self.assertIn(f"/run/n4/10.206.0.8.{nf}.sock", agent["args"])
        smf = (self.target / "files/smf").read_text()
        self.assertIn("sd: 010203", smf)
        cfg = yaml.safe_load(smf)["configuration"]
        self.assertEqual(cfg["urrThreshold"], 500000)
        self.assertEqual(cfg["urrPeriod"], 30)
        self.assertEqual(cfg["pfcp"]["pathPeers"], ["10.206.0.8"])
        self.assertEqual(cfg["pfcp"]["pathGracePeriod"], "2s")
        self.assertEqual(cfg["pfcp"]["listenAddr"], "10.206.0.2")
        upf = yaml.safe_load((self.target / "files/upf").read_text())
        self.assertEqual(upf["pfcp"]["addr"], "10.206.0.8")
        self.assertEqual(upf["pfcp"]["usageReportWindow"], 8)
        self.assertEqual(upf["gtpu"]["ifList"][0]["addr"], "upf.free5gc.org")

    def test_custom_usage_settings_survive_staging(self):
        path = self.target / "files/smf"
        original = path.read_text().replace("urrThreshold: 1000", "urrThreshold: 10000")
        path.write_text(original.replace("urrPeriod: 10", "urrPeriod: 100"))
        n4_paths.configure(self.values, self.target)
        cfg = yaml.safe_load(path.read_text())["configuration"]
        self.assertEqual((cfg["urrThreshold"], cfg["urrPeriod"]), (10000, 100))

    def test_staged_release_and_guards(self):
        n4_paths.configure(self.values, self.target)
        self.render("1.28.0", "native sidecars")
        self.values["splitTarget"] = "upf"
        self.render(error="single-Pod UPF")
        del self.values["splitTarget"]
        self.values["workloads"] = {}
        self.assertIn("upf-n4-b", self.render())
        self.values["n4PathHA"]["smf"]["a"] = self.values["n4PathHA"]["upf"]["a"]
        self.render(error="duplicate N4")

    def test_reject_unrecognized_config_before_writing(self):
        smf = self.target / "files/smf"
        old = smf.read_bytes()
        (self.target / "files/upf").write_text("pfcp: {}")
        with self.assertRaises(ValueError):
            n4_paths.configure(self.values, self.target)
        self.assertEqual(old, smf.read_bytes())
