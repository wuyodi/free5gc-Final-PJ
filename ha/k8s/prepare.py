#!/usr/bin/env python3
"""Stage the audited integrated Compose inputs for the single kind node; never copy live state."""
import argparse
import json
import os
NODE = "cndifp-p4-control-plane" if os.getenv("P4_CLUSTER") == "cndifp-p4" else "cndifp-ha-control-plane"
from pathlib import Path
import shutil
import subprocess
from upf_ha_config import with_backup
from relay_ha_config import with_backup as relay_with_backup

ROOT = Path(__file__).resolve().parents[2]


def translated(value):
    return value.replace("10.203.0.", "10.204.0.")


def configure_gnb(spec):
    command = ["/bin/sh", "-ec", "./nr-cli UERANSIM-gnb-208-93-1 -e status | grep -q '^is-ngap-up: true$'"]
    for container in spec["containers"]:
        container["startupProbe"] = {"exec": {"command": command}, "periodSeconds": 5, "timeoutSeconds": 3, "failureThreshold": 6}
        container["readinessProbe"] = {"exec": {"command": command}, "periodSeconds": 5, "timeoutSeconds": 3, "failureThreshold": 2}
        container["livenessProbe"] = {"exec": {"command": command}, "periodSeconds": 5, "timeoutSeconds": 3, "failureThreshold": 12}


def prepare(target, n4_path_ha=False):
    target.mkdir(mode=0o700)  # Refuse to overwrite a payload that may already be mounted.
    command = ["docker", "compose"]
    for name in ("compose", "n2-relay", "amf-ha", "amf-release", "upf-restoration", "smf-ha", "db-replica", "integrated"):
        command += ["-f", str(ROOT / "ha/lab" / (name + ".yaml"))]
    cfg = json.loads(subprocess.check_output(command + ["--profile", "ue", "--profile", "tools", "config", "--format", "json"], text=True))
    services = cfg["services"]
    aliases, networks = [], {}
    rename = lambda n: {"amf-endpoint": "amf", "smf-endpoint": "smf", "n2relay": "relay"}.get(n, n.removeprefix("free5gc-"))
    for name, svc in services.items():
        for net in svc.get("networks", {}).values():
            if not net or not net.get("ipv4_address"):
                continue
            ip = translated(net["ipv4_address"])
            networks[rename(name)] = ip
            aliases.append({"ip": ip, "hostnames": list(dict.fromkeys([name, rename(name)] + net.get("aliases", [])))})
    workloads, images, copied = {}, {}, {}
    for name, svc in services.items():
        if name in ("amf-endpoint", "smf-endpoint", "seed"):
            continue
        group = rename(name.removesuffix("-backup"))
        spec = workloads.setdefault(group, {"nodeSelector": {"kubernetes.io/hostname": NODE},
            "automountServiceAccountToken": False, "hostAliases": aliases, "terminationGracePeriodSeconds": 15,
            "containers": [], "volumes": []})
        image_id = svc["image"]
        image = "cndifp.local/runtime:" + image_id.removeprefix("sha256:")[:16]
        images[image] = image_id
        container = {"name": "backup" if name.endswith("-backup") else "active", "image": image,
                     "imagePullPolicy": "Never", "volumeMounts": []}
        if svc.get("entrypoint"):
            container["command"] = svc["entrypoint"]
        if svc.get("command"):
            container["args"] = [translated(x) for x in svc["command"]]
        container["env"] = [{"name": k, "value": translated(str(v))} for k, v in svc.get("environment", {}).items()]
        if svc.get("cap_add"):
            container["securityContext"] = {"capabilities": {"add": svc["cap_add"]}}
        if group == "ue":
            container["startupProbe"] = {"exec": {"command": ["test", "-d", "/sys/class/net/uesimtun0"]}, "periodSeconds": 5, "timeoutSeconds": 3, "failureThreshold": 18}
            container["securityContext"] = {"privileged": True}
            spec["volumes"].append({"name": "tun", "hostPath": {"path": "/dev/net/tun", "type": "CharDevice"}})
            container["volumeMounts"].append({"name": "tun", "mountPath": "/dev/net/tun"})
        for v in svc.get("volumes", []):
            source, destination = v["source"], v["target"]
            state = destination in ("/ha", "/ha-smf", "/data/db")
            if state:
                nodepath = "/opt/cndifp/state/" + group
                kind = "DirectoryOrCreate"
            else:
                src = Path(source)
                if source not in copied:
                    relative = "files/" + str(len(copied)) + "/" + src.name
                    dst = target / relative
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if src.is_dir():
                        shutil.copytree(src, dst)
                    elif src.suffix in (".yaml", ".yml", ".json"):
                        dst.write_text(translated(src.read_text()))
                    else:
                        shutil.copy2(src, dst)
                    copied[source] = relative
                nodepath = "/opt/cndifp/releases/" + target.name + "/" + copied[source]
                kind = "Directory" if src.is_dir() else "File"
            volume_name = "v" + str(len(spec["volumes"]))
            spec["volumes"].append({"name": volume_name, "hostPath": {"path": nodepath, "type": kind}})
            container["volumeMounts"].append({"name": volume_name, "mountPath": destination, "readOnly": not state})
            if state and group in ("amf", "smf") and "initContainers" not in spec:
                spec["initContainers"] = [{"name": "private-state", "image": image, "imagePullPolicy": "Never",
                    "command": ["/bin/sh", "-ec", "chmod 700 /state"],
                    "volumeMounts": [{"name": volume_name, "mountPath": "/state"}]}]
        spec["containers"].append(container)
        if group == "upf":
            shutil.copy2(Path(__file__).with_name("upf-entrypoint.sh"), target / "upf-entrypoint.sh")
            container["command"] = ["/bin/sh", "/ha-upf-entrypoint.sh"]
            spec["volumes"].append({"name": "entrypoint", "hostPath": {
                "path": "/opt/cndifp/releases/" + target.name + "/upf-entrypoint.sh", "type": "File"}})
            container["volumeMounts"].append({"name": "entrypoint", "mountPath": "/ha-upf-entrypoint.sh", "readOnly": True})
    if "gnb" in workloads:
        configure_gnb(workloads["gnb"])
    values = {"networks": networks, "workloads": workloads}
    if "upf" in workloads:
        values = with_backup(values, "/opt/cndifp/releases/" + target.name)
        shutil.copy2(Path(__file__).with_name("upf-owner.sh"), target / "upf-owner.sh")
    if "relay" in workloads:
        shutil.copy2(ROOT / "bin/n2relay", target / "n2relay")
        values = relay_with_backup(values, "/opt/cndifp/releases/" + target.name)
    if n4_path_ha:
        import n4_paths
        n4_paths.configure(values, target)
        n4_paths.build_agent(target)
    (target / "values.json").write_text(json.dumps(values, indent=2))
    if "seed" in services:
        seed = services["seed"]
        image = "cndifp.local/runtime:" + seed["image"].removeprefix("sha256:")[:16]
        images[image] = seed["image"]
        shutil.copytree(ROOT / "ha/lab/fixtures", target / "fixtures")
        job = {"apiVersion": "batch/v1", "kind": "Job", "metadata": {"name": "seed", "namespace": "free5gc-ha"},
            "spec": {"backoffLimit": 2, "template": {"spec": {"restartPolicy": "Never", "automountServiceAccountToken": False,
            "hostAliases": aliases, "containers": [{"name": "seed", "image": image, "imagePullPolicy": "Never",
            "command": seed["entrypoint"], "args": seed["command"],
            "volumeMounts": [{"name": "fixtures", "mountPath": "/fixtures", "readOnly": True}]}],
            "volumes": [{"name": "fixtures", "hostPath": {"path": "/opt/cndifp/releases/" + target.name + "/fixtures", "type": "Directory"}}]}}}}
        (target / "seed.json").write_text(json.dumps(job, indent=2))
    (target / "images.json").write_text(json.dumps(images, indent=2))
    print(f"Staged {len(workloads)} workloads and {len(images)} runtime images at {target}; live state excluded")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--n4-path-ha", action="store_true", help="stage two dedicated N4 paths and route agents")
    args = parser.parse_args()
    prepare(args.output.resolve(), args.n4_path_ha)
