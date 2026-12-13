import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import lab, probe, suite, report
sys.path.insert(0, str(lab.K8))
import split_slots
import ha_ownership


class SplitTests(unittest.TestCase):
    def stage(self, target):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "values.json"
            spec = {"containers": [{"name": slot, "image": "placeholder"} for slot in ("active", "backup")]}
            path.write_text(json.dumps({
                "networks": {"upf": "10.204.0.8", "relay": "10.204.0.19"},
                "workloads": {"upf": spec, "relay": spec}
            }))
            split_slots.configure(root, target)
            result = json.loads(path.read_text())
            helm = lab.K8 / "tools/helm"
            if helm.exists():
                rendered = subprocess.check_output([str(helm), "template", "test", str(lab.K8 / "chart"),
                                                    "-f", str(path)], text=True)
                for doc in rendered.split("---"):
                    if "kind: StatefulSet" in doc:
                        self.assertEqual("hostNetwork: true" in doc, "k8s.v1.cni.cncf.io/networks" not in doc)
            with self.assertRaises(ValueError):
                split_slots.configure(root, target)
            return result

    def test_combined(self):
        v = self.stage("both")
        self.assertEqual(v["splitTarget"], "both")
        self.assertEqual(suite.cases("pod-both", 1), suite.cases("pod", 1))
        peers = {}
        for n in ("relay", "upf"):
            standby = n + "-standby"
            self.assertEqual(probe.slot_name(n, "backup", "both"), standby)
            self.assertIn(standby, v["workloads"])
            peers[standby + "-0"] = n
        self.assertEqual(probe.slot_name("amf", "backup", "both"), "amf")
        r = dict(target="amf", fault="pod", variant="ha", peer_uids=peers,
                 peer_uids_after=peers.copy(), checkpoint_ready=True, replacement_session_active=True)
        self.assertTrue(report.split_pass_evidence(r, "both"))
        r["peer_uids_after"].pop("relay-standby-0")
        self.assertFalse(report.split_pass_evidence(r, "both"))

    def test_relay_only(self):
        v = self.stage("relay")
        for name, slot in (("relay", "active"), ("relay-standby", "backup")):
            self.assertTrue(v["workloads"][name]["hostNetwork"])
            self.assertEqual([c["name"] for c in v["workloads"][name]["containers"]], [slot])
        self.assertEqual(len(v["workloads"]["upf"]["containers"]), 2)

    def test_upf_only(self):
        v = self.stage("upf")
        for name in ("upf", "upf-standby"):
            spec = v["workloads"][name]
            self.assertFalse(spec.get("hostNetwork"))
            self.assertEqual(spec["containers"][0]["env"][-1]["value"], v["networks"][name])
        self.assertNotEqual(v["networks"]["upf"], v["networks"]["upf-standby"])
        self.assertNotIn("10.204.0.8", v["networks"].values())

    def test_owner_requires_single_shared_lock(self):
        def info(nf):
            slot = "backup" if nf.endswith("-standby") else "active"
            return {"status": {"containerStatuses": [{"name": slot, "state": {"running": {}}}]}}
        with patch.object(ha_ownership.t, "pod", side_effect=info):
            for result in (["owner 1", "owner 1"], ["owner 1", "waiting 2"], ["waiting 1", "waiting 1"]):
                with patch.object(ha_ownership.t, "run", side_effect=result):
                    with self.assertRaises(RuntimeError):
                        ha_ownership.owner("relay", True)
            with patch.object(ha_ownership.t, "run", side_effect=["waiting 1", "owner 1"]):
                self.assertEqual(ha_ownership.owner("relay", True), "backup")

    def test_host_network_has_no_multus_metadata(self):
        pod = {"metadata": {}, "spec": {"hostNetwork": True}}
        self.assertIsNone(probe.secondary_mac(pod, "10.204.0.19"))
        self.assertEqual(probe.ips(pod), [])

    def test_preserved_standby_and_sockets(self):
        pair = [["1", "100"], ["2", "200"]]
        peer = {"relay-standby-0": "unchanged"}
        r = dict(fault="pod", target="relay", owner_before="active", owner_after="backup",
                 peer_uids=peer, peer_uids_after=peer, socket_pair_preserved=True,
                 sockets_before=pair, sockets_after=pair, checkpoint_ready=True,
                 replacement_session_active=True)
        self.assertTrue(report.split_pass_evidence(r, "relay"))
        for change in (dict(owner_after="active"), dict(peer_uids_after={}),
                       dict(sockets_after=[]), dict(socket_pair_preserved=False)):
            self.assertFalse(report.split_pass_evidence(dict(r, **change), "relay"))

    def test_cases(self):
        for target in ("upf", "relay"):
            [r] = suite.cases("split-" + target, 1)
            self.assertEqual((r["target"], r["fault"], r["variant"]), (target, "pod", "ha"))
            self.assertEqual(probe.slot_name(target, "backup", target), target + "-standby")
            self.assertEqual(probe.slot_name(target, "backup", None), target)


if __name__ == "__main__":
    unittest.main()
