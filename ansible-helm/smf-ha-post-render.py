#!/usr/bin/env python3
"""Add the paired SMF/UPF HA options missing from the pinned chart."""
import argparse
import ipaddress
import sys

import yaml


def configure(documents, enterprise_id, concurrency):
    if not 1 <= enterprise_id <= 65535 or enterprise_id == 10415:
        raise ValueError("use the same non-3GPP enterprise ID on SMF and UPF")
    if not 1 <= concurrency <= 256:
        raise ValueError("eager concurrency must be between 1 and 256")
    smfs, upfs, smf_pools, reserved_pools = [], [], [], []
    for document in documents:
        if not document or document.get("kind") != "ConfigMap":
            continue
        data = document.get("data", {})
        if "smfcfg.yaml" in data:
            config = yaml.safe_load(data["smfcfg.yaml"])
            pfcp = config["configuration"]["pfcp"]
            if (pfcp.get("associationMode") != "sset"
                    or not pfcp.get("activeSetLease")
                    or not pfcp.get("sharedN4VIPInterface")):
                raise ValueError("HA rendering requires SSET, Lease and external N4 VIP")
            pfcp["takeoverEnterpriseId"] = enterprise_id
            pfcp["eagerTakeover"] = {"enabled": True, "concurrency": concurrency}
            smfs.append((pfcp["smfSetId"], pfcp["listenAddr"]))
            nodes = config["configuration"]["userplaneInformation"]["upNodes"]
            for node in nodes.values():
                for snssai in node.get("sNssaiUpfInfos", []):
                    for dnn in snssai.get("dnnUpfInfoList", []):
                        for pool in dnn.get("pools", []) + dnn.get("staticPools", []):
                            smf_pools.append(ipaddress.ip_network(pool["cidr"]))
            data["smfcfg.yaml"] = yaml.safe_dump(config, sort_keys=False)
        if "upfcfg.yaml" in data:
            config = yaml.safe_load(data["upfcfg.yaml"])
            if not any(dnn.get("ueIPv4Pool") for dnn in config.get("dnnList", [])):
                raise ValueError("shared-endpoint SSET requires a dedicated UPF IPv4 pool")
            config["pfcp"]["takeoverEnterpriseId"] = enterprise_id
            reserved_pools.extend(ipaddress.ip_network(dnn["ueIPv4Pool"])
                                  for dnn in config["dnnList"] if dnn.get("ueIPv4Pool"))
            upfs.append(config["pfcp"].get("smfSets", {}))
            data["upfcfg.yaml"] = yaml.safe_dump(config, sort_keys=False)
    if len(smfs) != 2 or len(upfs) != 1 or smfs[0] != smfs[1]:
        raise ValueError("expected two SMFs sharing one Set/VIP and one UPF")
    set_id, vip = smfs[0]
    if upfs[0].get(set_id, {}).get(set_id) != vip:
        raise ValueError("UPF must authorize the same SMF Set and shared VIP")
    if not smf_pools or any(pool.overlaps(reserved) for pool in smf_pools for reserved in reserved_pools):
        raise ValueError("SMF UE pools must exclude the reserved UPF IPv4 pool")
    return documents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("enterprise_id", type=int)
    parser.add_argument("concurrency", type=int)
    args = parser.parse_args()
    try:
        documents = configure(list(yaml.safe_load_all(sys.stdin)), args.enterprise_id, args.concurrency)
    except (ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        parser.exit(2, f"SMF HA configuration rejected: {error}\n")
    yaml.safe_dump_all(documents, sys.stdout, sort_keys=False)


if __name__ == "__main__":
    main()
