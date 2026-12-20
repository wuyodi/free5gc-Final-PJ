"""Stage the single-node N4 path overlay without changing the Compose inputs."""
import os
from pathlib import Path
import re
import subprocess


def _replace(text, key, old, new):
    # Keep all unrelated YAML scalars (notably slice identifiers) byte-for-byte.
    pattern = r"(?m)^" + re.escape(key + ": " + old) + r"(?=[ \t]*(?:#|$))"
    changed, count = re.subn(pattern, key + ": " + new, text)
    if count != 1:
        raise ValueError(f"expected one {key.strip()} for {old}, got {count}")
    return changed


def patch_config(nf, text, paths):
    smf, upf = paths["smf"]["endpoint"], paths["upf"]["endpoint"]
    if nf == "upf":
        for key in ("  addr", "  nodeID"):
            text = _replace(text, key, "upf.free5gc.org", upf)
        if "usageReportWindow:" not in text:
            text = text.replace("pfcp:\n", "pfcp:\n  usageReportWindow: 8\n", 1)
        return text
    if nf != "smf" or text.count("  pfcp:") != 1 or "pathGracePeriod:" in text:
        raise ValueError("unexpected SMF configuration")
    for key in ("    listenAddr", "    externalAddr", "    nodeID"):
        text = _replace(text, key, "smf.free5gc.org", smf)
    for key in ("        nodeID", "        addr"):
        text = _replace(text, key, "upf.free5gc.org", upf)
    if "    heartbeatInterval:" not in text:
        raise ValueError("N4 requires the HA lab heartbeat configuration")
    # The charging fixture reports every 1 KB. Use the core defaults for sustained N4 traffic.
    text = re.sub(r"(?m)^  urrThreshold: 1000(?=[ \t]*(?:#|$))", "  urrThreshold: 500000", text)
    text = re.sub(r"(?m)^  urrPeriod: 10(?=[ \t]*(?:#|$))", "  urrPeriod: 30", text)
    settings = ("    pathGracePeriod: 2s\n    pathAgentDir: /run/n4\n"
                f"    pathPeers:\n      - {upf}\n")
    return text.replace("    heartbeatInterval:", settings + "    heartbeatInterval:", 1)


def configure(values, target):
    """Only edit files in the newly created, unmounted release directory."""
    specs = values["workloads"]
    prefix = "/opt/cndifp/releases/" + target.name
    paths = {
        "enabled": True, "image": specs["ue"]["containers"][0]["image"],
        "agentBinary": prefix + "/n4-route-agent",
        "smf": {"endpoint": "10.206.0.2", "a": "10.202.0.2", "b": "10.203.0.2"},
        "upf": {"endpoint": "10.206.0.8", "a": "10.202.0.8", "b": "10.203.0.8"},
    }
    configs = {}
    for nf in ("smf", "upf"):
        spec = specs[nf]
        volumes = {v["name"]: v["hostPath"]["path"] for v in spec["volumes"] if "hostPath" in v}
        for c in spec["containers"]:
            [mount] = [m for m in c["volumeMounts"] if m["mountPath"] == f"/free5gc/config/{nf}cfg.yaml"]
            relative = Path(volumes[mount["name"]]).relative_to(prefix + "/files")
            path = (target / "files" / relative).resolve()
            if not path.is_relative_to((target / "files").resolve()):
                raise ValueError("invalid staged config path")
            if path not in configs:
                configs[path] = patch_config(nf, path.read_text(), paths)
    for path, contents in configs.items():
        path.write_text(contents)
    values["n4PathHA"] = paths


def preserve_peer_ips(node, paths):
    """Exclude only the lab's PFCP pair and standby probes from kind masquerading."""
    smf, upf = paths["smf"], paths["upf"]
    rules = []
    for sender, receiver in ((smf, upf), (upf, smf)):
        rules.append(["-s", sender["endpoint"], "-d", receiver["endpoint"],
                      "-p", "udp", "--sport", "8805", "--dport", "8805"])
    for slot in ("a", "b"):
        rules.append(["-s", smf[slot], "-d", upf[slot], "-p", "icmp", "--icmp-type", "echo-request"])
    for rule in rules:
        cmd = ["docker", "exec", node, "iptables", "-w", "5", "-t", "nat"]
        match = rule + ["-m", "comment", "--comment", "free5gc-ha-n4", "-j", "ACCEPT"]
        exists = subprocess.run(cmd + ["-C", "POSTROUTING", *match], capture_output=True)
        if exists.returncode == 1:
            subprocess.run(cmd + ["-I", "POSTROUTING", "1", *match], check=True)
        else:
            exists.check_returncode()


def build_agent(target):
    source = Path(__file__).resolve().parents[2] / "NFs/smf"
    subprocess.run(["go", "build", "-trimpath", "-mod=readonly", "-o", str(target / "n4-route-agent"),
                    "./cmd/n4-route-agent"], cwd=source, env=dict(os.environ, CGO_ENABLED="0"), check=True)
