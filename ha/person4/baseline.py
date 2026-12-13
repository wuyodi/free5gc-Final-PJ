#!/usr/bin/env python3
"""Stage all-original NF binaries with the common PR lab fixtures, single DB and direct N2."""

import argparse, copy, json, shutil, subprocess, time
from pathlib import Path
import lab

K8, LAB = lab.K8, lab.LAB
NODE = lab.NODE
NS = "free5gc-ha"


def translate(s):
    return str(s).replace("10.203.0.", "10.204.0.")


def envmap(env):
    if isinstance(env, list):
        return dict(v.split("=", 1) for v in env)
    return env or {}


def stage_payload(target, bins):
    target.mkdir(mode=0o700)
    cfg = json.loads(lab.read(*lab.compose(("compose",)), "config", "--format", "json"))
    services = cfg["services"]
    expected = set(lab.NF)
    if not expected <= {n.removeprefix("free5gc-") for n in services}:
        raise RuntimeError("baseline NF missing")
    networks = {}
    aliases = []
    workloads = {}
    images = {}
    copied = {}

    def rename(n):
        return n.removeprefix("free5gc-")

    for n, svc in services.items():
        for net in svc.get("networks", {}).values():
            if not net or not net.get("ipv4_address"):
                continue
            ip = translate(net["ipv4_address"])
            networks[rename(n)] = ip
            aliases.append(
                {
                    "ip": ip,
                    "hostnames": list(
                        dict.fromkeys([n, rename(n), *net.get("aliases", [])])
                    ),
                }
            )
    root = "/opt/cndifp/releases/" + target.name

    def image(svc):
        ident = svc["image"]
        tag = "cndifp.local/runtime:" + ident.removeprefix("sha256:")[:16]
        images[tag] = ident
        return tag

    def copy_file(src):
        src = Path(src)
        if src not in copied:
            rel = "files/" + str(len(copied)) + "/" + src.name
            dst = target / rel
            dst.parent.mkdir(parents=True)
            if src.is_dir():
                shutil.copytree(src, dst)
            elif src.suffix in (".yaml", ".yml", ".json"):
                dst.write_text(translate(src.read_text()))
            else:
                shutil.copy2(src, dst)
            copied[src] = rel
        return root + "/" + copied[src], "Directory" if src.is_dir() else "File"

    for n, svc in services.items():
        if n == "seed":
            continue
        group = rename(n)
        c = {
            "name": "active",
            "image": image(svc),
            "imagePullPolicy": "Never",
            "volumeMounts": [],
            "env": [
                {"name": k, "value": translate(v)}
                for k, v in envmap(svc.get("environment")).items()
            ],
        }
        for src, dst in [("entrypoint", "command"), ("command", "args")]:
            if svc.get(src):
                c[dst] = [translate(v) for v in svc[src]]
        if svc.get("working_dir"):
            c["workingDir"] = svc["working_dir"]
        if svc.get("cap_add"):
            c["securityContext"] = {"capabilities": {"add": svc["cap_add"]}}
        spec = {
            "nodeSelector": {"kubernetes.io/hostname": NODE},
            "automountServiceAccountToken": False,
            "hostAliases": aliases,
            "terminationGracePeriodSeconds": 15,
            "containers": [c],
            "volumes": [],
        }

        def mount(dst, path, kind, readonly=True):
            name = "v" + str(len(spec["volumes"]))
            spec["volumes"].append(
                {"name": name, "hostPath": {"path": path, "type": kind}}
            )
            c["volumeMounts"].append(
                {"name": name, "mountPath": dst, "readOnly": readonly}
            )

        for v in svc.get("volumes", []):
            dst = v["target"]
            src = Path(v["source"])
            if dst == "/data/db":
                mount(dst, "/opt/cndifp/state/db", "DirectoryOrCreate", False)
                continue
            if group in expected and dst == "/free5gc/" + group:
                src = bins / group
            path, kind = copy_file(src)
            mount(dst, path, kind)
        if group in expected and not any(
            m["mountPath"] == "/free5gc/" + group for m in c["volumeMounts"]
        ):
            raise RuntimeError("Missing upstream binary mount: " + group)
        if group == "upf":
            path, kind = copy_file(K8 / "upf-entrypoint.sh")
            mount("/ha-upf-entrypoint.sh", path, kind)
            c["command"] = ["/bin/sh", "/ha-upf-entrypoint.sh"]
        if group == "ue":
            mount("/dev/net/tun", "/dev/net/tun", "CharDevice", False)
            c["securityContext"] = {"privileged": True}
            c["startupProbe"] = {
                "exec": {"command": ["test", "-d", "/sys/class/net/uesimtun0"]},
                "periodSeconds": 5,
                "timeoutSeconds": 3,
                "failureThreshold": 18,
            }
        if group == "gnb":
            # Same application-level readiness gate as HA.
            import sys

            sys.path.insert(0, str(K8))
            from prepare import configure_gnb

            configure_gnb(spec)
        workloads[group] = spec
    # Second synthetic UE is added from the same fixture, not copied live state.
    spec = copy.deepcopy(workloads["ue"])
    c = spec["containers"][0]
    m = next(m for m in c["volumeMounts"] if m["mountPath"] == "/config/ue.yaml")
    v = next(v for v in spec["volumes"] if v["name"] == m["name"])
    config = (LAB / "config/ue.yaml").read_text()
    import sys

    sys.path.insert(0, str(K8))
    from multi_ue import subscriber

    identity, imei, imeisv = subscriber(2)
    substitutions = {
        "imsi-208930000000001": identity,
        "356938035643809": imei,
        "4370816125816151": imeisv,
    }
    for old, new in substitutions.items():
        if config.count(old) != 1:
            raise RuntimeError("Unexpected UE fixture identity")
        config = config.replace(old, new)
    (target / "ue2.yaml").write_text(translate(config))
    v["hostPath"]["path"] = root + "/ue2.yaml"
    networks["ue2"] = "10.204.0.52"
    workloads["ue2"] = spec
    # HA adds second UE with separate synthetic subscriber fixture; same seed interface.
    for i in (1, 2):
        folder = target / f"fixtures-{i}"
        shutil.copytree(LAB / "fixtures", folder)
        f = folder / "webconsole-subscription-data-reg-pdu-charging-offline.json"
        data = json.loads(f.read_text())
        data["ueId"] = "imsi-20893000000000" + str(i)
        f.write_text(json.dumps(data))
        seed = services["seed"]
        container = {
            "name": "seed",
            "image": image(seed),
            "imagePullPolicy": "Never",
            "command": seed["entrypoint"],
            "args": seed["command"],
            "volumeMounts": [
                {"name": "fixtures", "mountPath": "/fixtures", "readOnly": True}
            ],
        }
        if seed.get("working_dir"):
            container["workingDir"] = seed["working_dir"]
        job = {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {"name": "seed" if i == 1 else "seed-ue2", "namespace": NS},
            "spec": {
                "backoffLimit": 2,
                "template": {
                    "spec": {
                        "restartPolicy": "Never",
                        "automountServiceAccountToken": False,
                        "hostAliases": aliases,
                        "containers": [container],
                        "volumes": [
                            {
                                "name": "fixtures",
                                "hostPath": {
                                    "path": root + "/" + folder.name,
                                    "type": "Directory",
                                },
                            }
                        ],
                    }
                },
            },
        }
        (target / f"seed-{i}.json").write_text(json.dumps(job))
    values = {"networks": networks, "workloads": workloads}
    (target / "values.json").write_text(json.dumps(values, indent=2))
    (target / "images.json").write_text(json.dumps(images, indent=2))
    return values, images


def deploy(target, bins, result, diagnostic_no_ftp=False):
    lab.lab_ready()
    if json.loads(lab.kub("get", "statefulsets", "-o", "json"))["items"]:
        raise RuntimeError("Existing workloads: refused")
    lab.run(
        "docker",
        "exec",
        NODE,
        "sh",
        "-ec",
        'test ! -d /opt/cndifp/state || test -z "$(ls -A /opt/cndifp/state)"',
    )
    values, images = stage_payload(target, bins)
    if diagnostic_no_ftp:
        lab.disable_staged_ftp(target)
    for tag, image in images.items():
        lab.run("docker", "tag", image, tag)
    archive = subprocess.Popen(["docker", "save", *images], stdout=subprocess.PIPE)
    try:
        loaded = subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                NODE,
                "ctr",
                "-n",
                "k8s.io",
                "images",
                "import",
                "--platform",
                "linux/amd64",
                "-",
            ],
            stdin=archive.stdout,
            stdout=subprocess.DEVNULL,
            timeout=600,
        )
    finally:
        archive.stdout.close()
        archive.wait(timeout=60)
    if archive.returncode or loaded.returncode:
        raise RuntimeError("Image import failed")
    nodepath = "/opt/cndifp/releases/" + target.name
    lab.run("docker", "exec", NODE, "test", "!", "-e", nodepath)
    lab.run("docker", "exec", NODE, "mkdir", "-p", "/opt/cndifp/releases")
    lab.run("docker", "cp", target, NODE + ":" + nodepath)
    selected = set()

    def stage(names):
        selected.update(names)
        p = target / "stage.json"
        p.write_text(
            json.dumps(
                dict(
                    values,
                    workloads={n: values["workloads"][n] for n in sorted(selected)},
                )
            )
        )
        lab.run(
            K8 / "tools/helm",
            "upgrade",
            "--install",
            "free5gc-ha",
            K8 / "chart",
            "--kubeconfig",
            K8 / "runtime/kubeconfig",
            "-n",
            NS,
            "--reset-values",
            "-f",
            p,
        )
        for n in names:
            wait(
                lambda: lab.kub(
                    "get",
                    "pod",
                    n + "-0",
                    "-o",
                    'jsonpath={.status.conditions[?(@.type=="Ready")].status}',
                )
                == "True",
                n,
            )

    def wait(fn, label):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                if fn():
                    return
            except subprocess.CalledProcessError:
                pass
            time.sleep(1)
        raise RuntimeError("Startup gate failed: " + label)

    stage(["db"])
    wait(
        lambda: "1"
        == lab.kub(
            "exec",
            "db-0",
            "--",
            "mongo",
            "--quiet",
            "--eval",
            "db.adminCommand({ping:1}).ok",
        ),
        "MongoDB ping",
    )
    stage(["nrf"])
    wait(
        lambda: lab.kub("exec", "nrf-0", "--", "nc", "-z", "10.204.0.10", "8000") == "",
        "NRF SBI",
    )
    stage(
        [
            n
            for n in values["workloads"]
            if n not in selected and n not in ("gnb", "ue", "ue2")
        ]
    )
    for i in (1, 2):
        lab.run(*lab.K, "apply", "-f", target / f"seed-{i}.json")
        lab.run(
            *lab.K,
            "wait",
            "--for=condition=complete",
            "job/" + ("seed" if i == 1 else "seed-ue2"),
            "--timeout=90s",
        )
    stage(["gnb"])
    wait(
        lambda: "NG Setup procedure is successful" in lab.kub("logs", "gnb-0"),
        "NG setup",
    )
    stage(["ue"])
    stage(["ue2"])
    result["pings"] = {}
    result["ng_setup"] = True
    result["ue_ready"] = {}
    for name in ("ue", "ue2"):
        log = lab.kub("logs", name + "-0")
        result["ue_ready"][name] = (
            "Sending Initial Registration" in log
            and "PDU Session establishment is successful" in log
        )
    if not all(result["ue_ready"].values()):
        raise RuntimeError("UE registration/session evidence missing")
    for n in ("ue", "ue2"):
        result["pings"][n] = "5 packets transmitted, 5 received" in lab.kub(
            "exec",
            n + "-0",
            "--",
            "ping",
            "-n",
            "-c",
            "5",
            "-W",
            "2",
            "-I",
            "uesimtun0",
            "10.204.0.1",
        )
    result["passed"] = all(result["pings"].values())
    result["workloads"] = sorted(selected)
    if not result["passed"]:
        raise RuntimeError("Baseline traffic failed")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bins", type=Path, required=True)
    p.add_argument("--payload", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--diagnostic-no-ftp", action="store_true")
    p.add_argument("--ftp-control", action="store_true")
    a = p.parse_args()
    r = {
        "passed": False,
        "scope": "single VM; all 10 official NF binaries; one DB; no N2 relay or HA overlays; common lab config/runtime; not official stock deployment tooling",
    }
    if a.ftp_control:
        r["scope"] = "Diagnostic baseline with serialized CHF FTP uploads and nine original NFs"
    try:
        if a.output.exists():
            raise RuntimeError("Output exists")
        deploy(a.payload.resolve(), a.bins.resolve(), r, a.diagnostic_no_ftp)
    except Exception as e:
        r["passed"] = False
        r["error"] = str(e)
        raise
    finally:
        if not a.output.exists():
            lab.dump(a.output, r)


if __name__ == "__main__":
    main()
