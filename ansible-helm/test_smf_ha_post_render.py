import copy
import importlib.util
from pathlib import Path
import unittest

import yaml

spec = importlib.util.spec_from_file_location("ha_render", Path(__file__).with_name("smf-ha-post-render.py"))
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


def fixture():
    smf = {"kind": "ConfigMap", "data": {"smfcfg.yaml": yaml.safe_dump({
        "configuration": {"pfcp": {"associationMode": "sset", "activeSetLease": True,
            "sharedN4VIPInterface": "n4", "smfSetId": "smf.example.net", "listenAddr": "192.0.2.3"},
            "userplaneInformation": {"upNodes": {"UPF": {"sNssaiUpfInfos": [
                {"dnnUpfInfoList": [{"pools": [{"cidr": "10.60.0.0/17"}]}]}
            ]}}}}
    })}}
    upf = {"kind": "ConfigMap", "data": {"upfcfg.yaml": yaml.safe_dump({
        "pfcp": {"smfSets": {"smf.example.net": {"smf.example.net": "192.0.2.3"}}},
        "dnnList": [{"dnn": "internet", "cidr": "10.60.0.0/16", "ueIPv4Pool": "10.60.128.0/17"}]
    })}}
    return [smf, copy.deepcopy(smf), upf, {"kind": "Service", "metadata": {"name": "sbi"}}]


class SharedVIPRendering(unittest.TestCase):
    def test_pair_has_matching_fencing_and_eager_settings(self):
        documents = fixture()
        service = copy.deepcopy(documents[-1])
        renderer.configure(documents, 4242, 16)
        for document in documents[:2]:
            pfcp = yaml.safe_load(document["data"]["smfcfg.yaml"])["configuration"]["pfcp"]
            self.assertEqual(pfcp["takeoverEnterpriseId"], 4242)
            self.assertEqual(pfcp["eagerTakeover"], {"enabled": True, "concurrency": 16})
        upf = yaml.safe_load(documents[2]["data"]["upfcfg.yaml"])
        self.assertEqual(upf["pfcp"]["takeoverEnterpriseId"], 4242)
        self.assertEqual(upf["dnnList"][0]["ueIPv4Pool"], "10.60.128.0/17")
        self.assertEqual(documents[-1], service)

    def test_rejects_incomplete_pair(self):
        with self.assertRaises(ValueError):
            renderer.configure(fixture()[1:], 4242, 16)

    def test_rejects_wrong_vip(self):
        documents = fixture()
        documents[2]["data"]["upfcfg.yaml"] = documents[2]["data"]["upfcfg.yaml"].replace("192.0.2.3", "192.0.2.4")
        with self.assertRaises(ValueError):
            renderer.configure(documents, 4242, 16)

    def test_rejects_missing_pool(self):
        documents = fixture()
        config = yaml.safe_load(documents[2]["data"]["upfcfg.yaml"])
        del config["dnnList"][0]["ueIPv4Pool"]
        documents[2]["data"]["upfcfg.yaml"] = yaml.safe_dump(config)
        with self.assertRaises(ValueError):
            renderer.configure(documents, 4242, 16)

    def test_rejects_overlapping_ue_pools(self):
        documents = fixture()
        documents[0]["data"]["smfcfg.yaml"] = documents[0]["data"]["smfcfg.yaml"].replace("10.60.0.0/17", "10.60.0.0/16")
        with self.assertRaises(ValueError):
            renderer.configure(documents, 4242, 16)

    def test_rejects_invalid_fencing_and_workers(self):
        for enterprise, concurrency in [(0, 16), (10415, 16), (65536, 16), (4242, 0), (4242, 257)]:
            with self.subTest(enterprise=enterprise, concurrency=concurrency), self.assertRaises(ValueError):
                renderer.configure(fixture(), enterprise, concurrency)


if __name__ == "__main__":
    unittest.main()
