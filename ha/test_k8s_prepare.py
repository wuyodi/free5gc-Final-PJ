import importlib.util
import sys
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "k8s"))

spec = importlib.util.spec_from_file_location("k8s_prepare", Path(__file__).parent / "k8s/prepare.py")
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


class K8SPrepareTest(unittest.TestCase):
    def test_fresh_relay_stages_binary_and_both_slots(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'bin').mkdir()
            binary = root / 'bin/n2relay'
            binary.write_bytes(b'candidate')
            cfg = {'services': {'n2relay': {'image': 'sha256:' + 'a' * 64,
                'command': ['./n2relay', '-listen', '10.203.0.19:38412', '-backend', '10.203.0.18:38412'],
                'volumes': [{'source': str(binary), 'target': '/free5gc/n2relay'}]}}}
            target = root / 'payload'
            with patch.object(prepare, 'ROOT', root), patch.object(prepare.subprocess, 'check_output', return_value=json.dumps(cfg)):
                prepare.prepare(target)
            spec = json.loads((target / 'values.json').read_text())['workloads']['relay']
            self.assertEqual([c['name'] for c in spec['containers']], ['active', 'backup'])
            self.assertEqual((target / 'n2relay').read_bytes(), binary.read_bytes())
            self.assertEqual(spec['volumes'][0]['hostPath']['path'], '/opt/cndifp/releases/payload/n2relay')

    def test_shared_state_is_fresh_and_configs_use_separate_network(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "amf.yaml"
            source.write_text("bindingIPv4: 10.203.0.18\n")
            service = {"image": "sha256:" + "a" * 64,
                       "volumes": [{"source": str(source), "target": "/config/amf.yaml"},
                                   {"source": "/must-not-read-live-state", "target": "/ha"}]}
            cfg = {"services": {"amf-endpoint": {"networks": {"net": {"ipv4_address": "10.203.0.18"}}},
                                "free5gc-amf": service, "free5gc-amf-backup": service}}
            target = root / "payload"
            with patch.object(prepare.subprocess, "check_output", return_value=json.dumps(cfg)):
                prepare.prepare(target)
            values = json.loads((target / "values.json").read_text())
            amf = values["workloads"]["amf"]
            self.assertEqual(len(amf["containers"]), 2)
            self.assertEqual(amf["initContainers"][0]["command"], ["/bin/sh", "-ec", "chmod 700 /state"])
            self.assertEqual(values["networks"]["amf"], "10.204.0.18")
            state = [v for v in amf["volumes"] if v["hostPath"]["type"] == "DirectoryOrCreate"]
            self.assertEqual([v["hostPath"]["path"] for v in state], ["/opt/cndifp/state/amf"] * 2)
            self.assertIn("10.204.0.18", next((target / "files").rglob("amf.yaml")).read_text())
            self.assertIn("10.203.0.18", source.read_text())
            with self.assertRaises(FileExistsError):
                prepare.prepare(target)

    def test_gnb_health_checks_require_ngap_not_just_a_running_process(self):
        spec = {"containers": [{"name": "active"}]}
        prepare.configure_gnb(spec)
        container = spec["containers"][0]
        for key in ("startupProbe", "readinessProbe", "livenessProbe"):
            self.assertIn("is-ngap-up: true", container[key]["exec"]["command"][-1])
            self.assertEqual(container[key]["timeoutSeconds"], 3)
        self.assertGreater(container["livenessProbe"]["failureThreshold"], container["readinessProbe"]["failureThreshold"])

    def test_fixed_session_ue_retries_failed_startup(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "payload"
            cfg = {"services": {"ue": {"image": "sha256:" + "a" * 64}}}
            with patch.object(prepare.subprocess, "check_output", return_value=json.dumps(cfg)):
                prepare.prepare(target)
            container = json.loads((target / "values.json").read_text())["workloads"]["ue"]["containers"][0]
            self.assertEqual(container["startupProbe"]["exec"]["command"], ["test", "-d", "/sys/class/net/uesimtun0"])
            self.assertNotIn("livenessProbe", container)

    def test_fresh_upf_has_fenced_standby(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "payload"
            cfg = {"services": {"free5gc-upf": {"image": "sha256:" + "a" * 64, "command": ["./upf"]}}}
            with patch.object(prepare.subprocess, "check_output", return_value=json.dumps(cfg)):
                prepare.prepare(target)
            spec = json.loads((target / "values.json").read_text())["workloads"]["upf"]
            self.assertEqual([c["name"] for c in spec["containers"]], ["active", "backup"])
            self.assertTrue((target / "upf-owner.sh").is_file())
            for c in spec["containers"]:
                self.assertEqual(c["command"], ["/bin/sh", "/ha-upf-owner.sh"])
                self.assertIn({"name": "ha-lock", "mountPath": "/ha-upf"}, c["volumeMounts"])
