#!/usr/bin/env python3
"""Person 4: isolated fresh-VM orchestration for PR #5. Never resets live state."""

import fcntl, tempfile, signal
import argparse, datetime as dt, hashlib, json, os, platform, re, shutil, subprocess, sys, time
from pathlib import Path

os.environ["P4_CLUSTER"] = "cndifp-p4"
NODE = "cndifp-p4-control-plane"
ROOT = Path(__file__).resolve().parents[2]
K8 = ROOT / "ha/k8s"
LAB = ROOT / "ha/lab"
HERE = Path(__file__).resolve().parent
K = [
    str(K8 / "tools/kubectl"),
    "--kubeconfig",
    str(K8 / "runtime/kubeconfig"),
    "-n",
    "free5gc-ha",
]
NF = ("amf", "smf", "upf", "nrf", "ausf", "udm", "udr", "pcf", "nssf", "chf")
OVERLAYS = (
    "compose",
    "n2-relay",
    "amf-ha",
    "amf-release",
    "upf-restoration",
    "smf-ha",
    "db-replica",
    "integrated",
)


def run(*args, cwd=ROOT, capture=False, timeout=1200):
    print("+", " ".join(map(str, args)), flush=True, file=sys.stderr)
    cmd = list(map(str, args))
    if len(cmd) > 1 and Path(cmd[1]).name in ("db_failover.py", "integrated.py"):
        with subprocess.Popen(cmd, cwd=cwd) as proc:
            try:
                if proc.wait(timeout=timeout):
                    raise subprocess.CalledProcessError(proc.returncode, cmd)
            except BaseException:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=160)
                raise
        return
    return subprocess.run(
        cmd,
        cwd=cwd,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        timeout=timeout,
    ).stdout


def read(*a, **kw):
    return run(*a, capture=True, **kw).strip()


def kub(*a):
    return read(*K, *a, timeout=120)


def sha(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def dump(p, x):
    with Path(p).open("x") as f:
        json.dump(x, f, indent=2)
        f.write("\n")


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def compose(overlays):
    return [
        "docker",
        "compose",
        *[v for n in overlays for v in ("-f", str(LAB / (n + ".yaml")))],
        "--profile",
        "ue",
        "--profile",
        "tools",
    ]


def image_ids():
    return sorted(
        set(
            read(*compose(OVERLAYS), "config", "--images").splitlines()
            + read(*compose(("compose",)), "config", "--images").splitlines()
        )
    )


def inspect_images(ids):
    if not ids or any(not re.fullmatch("sha256:[0-9a-f]{64}", i) for i in ids):
        raise RuntimeError("Unpinned runtime image")
    images = {
        i: read("docker", "image", "inspect", "--format", "{{.Id}}", i, timeout=30)
        for i in ids
    }
    if any(k != v for k, v in images.items()):
        raise RuntimeError("Runtime image ID mismatch")
    return images


def command(name):
    if not shutil.which(name):
        raise RuntimeError("Missing command: " + name)


def preflight():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("Requires Linux x86_64 VM")
    for name in (
        "docker",
        "git",
        "go",
        "make",
        "curl",
        "rg",
        "openssl",
        "sha256sum",
        "tar",
        "bash",
    ):
        command(name)
    if (
        not Path("/sys/module/sctp").exists()
        or not Path("/dev/net/tun").is_char_device()
        or not Path("/sys/module/gtp5g").exists()
    ):
        raise RuntimeError("Load gtp5g and enable /dev/net/tun first")
    if Path("/sys/module/gtp5g/version").read_text().strip() != "0.9.5":
        raise RuntimeError("Expected loaded gtp5g 0.9.5")
    if not re.search(r"\bgo1\.26\.2\b", read("go", "version")):
        raise RuntimeError("Expected Go 1.26.2")
    run("docker", "info", capture=True)
    run("docker", "compose", "version", capture=True)
    names = read("docker", "ps", "-a", "--format", "{{.Names}}").splitlines()
    if "cndifp-p4-control-plane" in names:
        raise RuntimeError(
            "Existing cndifp-p4 node: use a genuinely fresh VM or explicitly restored empty snapshot; no deletion performed"
        )
    blockers = []
    if (
        "cndifp-ha-control-plane"
        in read("docker", "ps", "--format", "{{.Names}}").splitlines()
        and int(Path("/proc/sys/fs/inotify/max_user_instances").read_text()) <= 128
    ):
        blockers.append(
            "Two kind clusters exhausted inotify at 128 on the lab VM; raise the instance limit or use a separate VM"
        )
    docker_root = Path(read("docker", "info", "--format", "{{.DockerRootDir}}"))
    if docker_root.exists() and shutil.disk_usage(docker_root).free < 4 * 1024**3:
        blockers.append(
            f"Only {shutil.disk_usage(docker_root).free} bytes free on Docker storage; allow space for the node, image imports, binaries and three databases"
        )
    if blockers:
        raise RuntimeError(" | ".join(blockers))
    if read(
        "git",
        "status",
        "--porcelain",
        "--untracked-files=no",
        "--ignore-submodules=all",
    ):
        raise RuntimeError("Tracked project modifications: use a clean PR #5 checkout")
    pins_for(ROOT)
    if any(
        (K8 / "runtime" / n).exists()
        for n in ("kubeconfig", "person4.json", "case-used", "verification-used")
    ):
        raise RuntimeError("Use an empty dedicated checkout; stale kubeconfig present")


def prepare_inputs():
    run("bash", LAB / "prepare.sh")
    source = (LAB / "config/smfCfg.yaml").read_text()
    if source.count("  pfcp:") != 1:
        raise RuntimeError("Unexpected PFCP config layout")
    (LAB.parent / "runtime/upf-restoration-smf.yaml").write_text(
        source.replace(
            "  pfcp:",
            "  pfcp:\n    heartbeatInterval: 200ms\n    retransTimeout: 100ms\n    assocFailRetryInterval: 200ms #",
        )
    )
    run("python3", LAB / "db_replica.py", "prepare")


def apply_chf():
    patch = ROOT / "ha/contributions/chf-project-snapshot.patch"
    sub = ROOT / "NFs/chf"
    run("git", "-C", sub, "apply", "--check", patch)
    run("git", "-C", sub, "apply", patch)


def pins_for(root):
    pins = {}
    for name in NF:
        src = root / "NFs" / name
        pin = read("git", "-C", root, "rev-parse", "HEAD:NFs/" + name)
        if read("git", "-C", src, "rev-parse", "HEAD") != pin or read(
            "git", "-C", src, "status", "--porcelain", "--ignored"
        ):
            raise RuntimeError("Missing, modified or unpinned NF: " + name)
        pins[name] = pin
    return pins


def locked_ftp_build(source, binary):
    """Apply only the project's FTP serialization fix to a disposable CHF copy."""
    patch = ROOT / "ha/contributions/chf-project-snapshot.patch"
    with tempfile.TemporaryDirectory(prefix="p4-chf-") as folder:
        copy = Path(folder) / "chf"
        shutil.copytree(source, copy, ignore=shutil.ignore_patterns(".git"))
        run("git", "apply", "--include=internal/cgf/cgf.go", patch, cwd=copy)
        file = Path("internal/cgf/cgf.go")
        if sha(copy / file) == sha(source / file):
            raise RuntimeError("CHF serialization patch was not applied")
        run("env", "CGO_ENABLED=0", "go", "build", "-trimpath", "-mod=readonly",
            "-o", binary, "./cmd", cwd=copy)
        return sha(copy / file)


def upstream_build(path, commit, out):
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise RuntimeError("Supply full official free5GC superproject commit")
    origin = read("git", "-C", path, "remote", "get-url", "origin")
    if origin.rstrip("/").removesuffix(".git") not in (
        "https://github.com/free5gc/free5gc",
        "git@github.com:free5gc/free5gc",
        "ssh://git@github.com/free5gc/free5gc",
    ):
        raise RuntimeError("Expected official upstream free5GC origin")
    if read("git", "-C", path, "rev-parse", "HEAD") != commit or read(
        "git", "-C", path, "status", "--porcelain"
    ):
        raise RuntimeError("Upstream checkout must be clean and pinned")
    pins_for(path)
    out.mkdir()
    pins = {}
    for nf in NF:
        src = path / "NFs" / nf
        if read("git", "-C", src, "status", "--porcelain"):
            raise RuntimeError("Dirty upstream NF: " + nf)
        pins[nf] = read("git", "-C", src, "rev-parse", "HEAD")
        run(
            "env",
            "CGO_ENABLED=0",
            "go",
            "build",
            "-mod=readonly",
            "-o",
            out / nf,
            "./cmd",
            cwd=src,
        )
        if read("git", "-C", src, "status", "--porcelain"):
            raise RuntimeError("Build changed upstream source: " + nf)
    return pins


def provenance(variant, images, binaries, pins):
    return {
        "variant": variant,
        "at": stamp(),
        "project_commit": read("git", "rev-parse", "HEAD"),
        "project_submodules": read("git", "submodule", "status", "--recursive"),
        "nf_commits": pins,
        "binary_sha256": {n: sha(binaries / n) for n in NF},
        "runtime_image_ids": images,
        "kernel": platform.release(),
        "gtp5g": Path("/sys/module/gtp5g/version").read_text().strip(),
        "go": read("go", "version"),
        "cpu_count": os.cpu_count(),
        "memory_bytes": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
        "scope": "single VM, test fixture configuration; baseline uses unmodified upstream NF binaries with common lab infrastructure",
    }


def disable_staged_ftp(payload):
    """Change only the staged CHF gateway setting for diagnostic runs."""
    [path] = (payload / "files").glob("*/chfCfg.yaml")
    text = path.read_text()
    key = "  cgf:\n    enable: true\n"
    if text.count(key) != 1:
        raise RuntimeError("Unexpected CHF gateway configuration")
    path.write_text(text.replace(key, "  cgf:\n    enable: false\n"))


def fresh(a):
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    build = None
    state = {"passed": False, "variant": a.variant, "started": stamp()}
    try:
        paths = getattr(a, "n4_path_ha", False)
        if paths and (a.variant != "ha" or getattr(a, "split_target", None) in ("upf", "both")):
            raise ValueError("N4 path HA requires --variant ha and colocated UPF slots")
        preflight()
        if a.images:
            imagefile = a.images.resolve()
            expected = Path(str(imagefile) + ".sha256").read_text().split()[0]
            if not re.fullmatch("[0-9a-f]{64}", expected) or sha(imagefile) != expected:
                raise RuntimeError("Runtime image archive SHA256 mismatch")
            run("docker", "load", "-i", imagefile)
        prepare_inputs()
        images = inspect_images(image_ids())
        if a.variant == "ha":
            apply_chf()
            try:
                run("make", "local-ha")
            finally:
                run(
                    "git",
                    "-C",
                    ROOT / "NFs/chf",
                    "apply",
                    "--reverse",
                    ROOT / "ha/contributions/chf-project-snapshot.patch",
                )
            bins = ROOT / "bin"
            pins = {
                n: read("git", "-C", ROOT / "NFs" / n, "rev-parse", "HEAD") for n in NF
            }
        else:
            if not a.upstream or not a.upstream_commit:
                raise RuntimeError("Baseline requires --upstream and --upstream-commit")
            (K8 / "runtime").mkdir(parents=True, exist_ok=True)
            build = tempfile.TemporaryDirectory(dir=K8 / "runtime")
            bins = Path(build.name) / "upstream-bin"
            pins = upstream_build(a.upstream.resolve(), a.upstream_commit, bins)
        ftp_control = getattr(a, "ftp_control", False)
        if ftp_control and getattr(a, "diagnostic_no_ftp", False):
            raise ValueError("FTP control requires export enabled")
        if ftp_control and a.variant == "baseline":
            original = sha(bins / "chf")
            patched = locked_ftp_build(a.upstream.resolve() / "NFs/chf", bins / "chf")
        prov = provenance(a.variant, images, bins, pins)
        if getattr(a, "patched_ab", False):
            if not ftp_control:
                raise ValueError("Patched comparison requires FTP checks")
            prov["patched_ab"] = True
        if ftp_control:
            prov["ftp_control"] = True
            prov["scope"] = "FTP-enabled diagnostic comparison with serialized CHF uploads"
            if a.variant == "baseline":
                prov["original_chf_sha256"] = original
                prov["patched_cgf_source_sha256"] = patched
                prov["chf_patch_sha256"] = sha(ROOT / "ha/contributions/chf-project-snapshot.patch")
        if a.variant == "baseline":
            prov["upstream_superproject"] = a.upstream_commit
        else:
            prov["chf_patch_sha256"] = sha(
                ROOT / "ha/contributions/chf-project-snapshot.patch"
            )
        if a.variant == "ha":
            prov["relay_sha256"] = sha(bins / "n2relay")
        diagnostic = getattr(a, "diagnostic_no_ftp", False)
        if diagnostic:
            prov["diagnostic_no_ftp"] = True
        split = getattr(a, "split_target", None)
        if split:
            if a.variant != "ha" or split not in ("upf", "relay", "both"):
                raise ValueError("Invalid split experiment")
            prov["split_target"] = split
            prov["scope"] = "Single-node split Pod diagnostic: " + split
        dump(out / "build.json", prov)
        run("bash", K8 / "bootstrap.sh")
        lab_ready()
        cache = getattr(a, "network_cache", None)
        if cache:
            prov["network_cache_sha256"] = sha(cache)
            with cache.open("rb") as stream:
                subprocess.run(["docker", "exec", "-i", NODE, "ctr", "-n", "k8s.io",
                                "images", "import", "--platform", "linux/amd64", "-"],
                               stdin=stream, check=True, timeout=150, stdout=subprocess.DEVNULL)
        run("bash", K8 / "network.sh")
        prov["lab_uid"] = json.loads(
            kub("get", "namespace", "free5gc-ha", "-o", "json")
        )["metadata"]["uid"]
        prov["node_uid"] = lab_ready()
        run("python3", K8 / "network_check.py", "--output", out / "network.json")
        # Payload names are unique; no pre-existing release directory may be reused.
        payload = K8 / "runtime" / ("person4-" + str(time.time_ns()))
        if a.variant == "ha":
            run("python3", K8 / "prepare.py", "--output", payload, *(["--n4-path-ha"] if paths else []))
            if paths:
                prov["n4_route_agent_sha256"] = sha(payload / "n4-route-agent")
            if split:
                sys.path.insert(0, str(K8))
                from split_slots import configure
                configure(payload, split)
            if diagnostic:
                disable_staged_ftp(payload)
            run(
                "python3",
                K8 / "deploy.py",
                "--payload",
                payload,
                "--output",
                out / "deploy.json",
            )
        else:
            run(
                "python3",
                HERE / "baseline.py",
                *(["--diagnostic-no-ftp"] if diagnostic else []),
                *(["--ftp-control"] if ftp_control else []),
                "--bins",
                bins,
                "--payload",
                payload,
                "--output",
                out / "deploy.json",
            )
        for gate in ("network", "deploy"):
            if (
                json.loads((out / (gate + ".json")).read_text()).get("passed")
                is not True
            ):
                raise RuntimeError("Failed " + gate)
        if diagnostic or ftp_control:
            [cfg] = (payload / "files").glob("*/chfCfg.yaml")
            live = kub("exec", "chf-0", "--", "cat", "/free5gc/config/chfcfg.yaml")
            expected = "true" if ftp_control else "false"
            if live.strip() != cfg.read_text().strip() or f"  cgf:\n    enable: {expected}\n" not in live:
                raise RuntimeError("Live CHF diagnostic configuration mismatch")
            prov["staged_chf_sha256"] = sha(cfg)
        record(out, prov, payload)
        shutil.rmtree(payload)  # Payload was copied into the dedicated node.
        state["passed"] = True
    except Exception as exc:
        state["error"] = str(exc)
        raise
    finally:
        state["finished"] = stamp()
        dump(out / "fresh.json", state)
        if build:
            build.cleanup()


def export(a):
    path = a.output.resolve()
    side = Path(str(path) + ".sha256")
    if path.exists() or side.exists():
        raise RuntimeError("Output exists")
    ids = image_ids()
    inspect_images(ids)
    run("docker", "save", "-o", path, *ids)
    with side.open("x") as f:
        f.write(f"{sha(path)}  {path.name}\n")


MARK = K8 / "runtime/person4.json"


def record(out, prov, payload):
    prov["payload_sha256"] = sha(payload / "values.json")
    prov["config_sha256"] = {
        str(p.relative_to(LAB)): sha(p)
        for d in ["config", "fixtures"]
        for p in sorted((LAB / d).rglob("*"))
        if p.is_file()
    }
    prov["tools_sha256"] = {
        p.name: sha(p)
        for p in sorted((K8 / "tools").iterdir())
        if p.name in ("kubectl", "kind", "helm", "bridge")
    }
    prov["os"] = platform.freedesktop_os_release()["PRETTY_NAME"]
    prov["kind_sha256"] = sha(K8 / "kind.yaml")
    prov["multus_sha256"] = sha(K8 / "multus.yaml")
    prov["docker_node"] = read("docker", "inspect", "--format", "{{.Id}}", NODE)
    dump(out / "provenance.json", prov)
    dump(MARK, prov)


def lab_ready():
    # Verify dedicated kind lab and never use user's default kubeconfig.
    if not (K8 / "runtime/kubeconfig").is_file():
        raise RuntimeError("Missing project kubeconfig")
    nodes = json.loads(kub("get", "nodes", "-o", "json"))["items"]
    if [n["metadata"]["name"] for n in nodes] != ["cndifp-p4-control-plane"]:
        raise RuntimeError("Wrong Kubernetes cluster")

    return nodes[0]["metadata"]["uid"]


def owned(variant="ha"):
    prov = json.loads(MARK.read_text())
    if variant and (MARK.parent / "case-used").exists():
        raise RuntimeError("Measurement already consumed this lab")
    if variant and prov["variant"] != variant:
        raise RuntimeError("Wrong lab variant")
    if (
        lab_ready() != prov["node_uid"]
        or read("docker", "inspect", "--format", "{{.Id}}", NODE) != prov["docker_node"]
        or json.loads(kub("get", "namespace", "free5gc-ha", "-o", "json"))["metadata"][
            "uid"
        ]
        != prov["lab_uid"]
    ):
        raise RuntimeError("Deployment identity changed; refusing to mutate")
    return prov


def db_repeat(a):
    owned()
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (MARK.parent / "verification-used").touch()
    result = {
        "expected_rounds": a.rounds,
        "rounds": [],
        "scope": "primary container pause; one UE; intentional UE replacement by original db_failover.py",
        "passed": False,
    }
    try:
        for i in range(1, a.rounds + 1):
            path = out / f"round-{i:02}.json"
            owned()
            try:
                run("python3", K8 / "db_failover.py", "--output", path)
            finally:
                try:
                    row = json.loads(path.read_text())
                except (OSError, ValueError):
                    row = {"passed": False, "error": "missing or truncated DB result"}
                result["rounds"].append(dict(row, round=i))
            if not result["rounds"][-1]["passed"]:
                raise RuntimeError("DB round failed")
        result["passed"] = len(result["rounds"]) == a.rounds and all(
            r.get("passed") and r.get("all_members_restored") for r in result["rounds"]
        )
        if not result["passed"]:
            raise RuntimeError("DB postflight incomplete")
    finally:
        dump(out / "summary.json", result)


def verify(a):
    owned()
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if not a.inject:
        raise RuntimeError("Use --inject to authorize test-only NF/DB faults")
    (MARK.parent / "verification-used").touch()
    if a.db_rounds:
        db_repeat(argparse.Namespace(output=out / "db", rounds=a.db_rounds))
    owned()
    run(
        "python3",
        K8 / "integrated.py",
        "--payload",
        K8 / "runtime" / ("p4-integrated-" + str(time.time_ns())),
        "--output",
        out / "integrated.json",
    )
    for i in range(1, a.demo_rounds + 1):
        owned()
        run("python3", K8 / "demo.py", "--output-dir", out / f"demo-{i:02}")


def add_ue(a):
    owned()
    sys.path.insert(0, str(K8))
    import multi_ue

    multi_ue.add_ue(K8 / "runtime" / ("p4-ue2-" + str(time.time_ns())))


def acceptance(a):
    root = a.output.resolve()
    root.mkdir(parents=True)
    a.output = root / "deployment"
    fresh(a)
    a.output = root / "verification"
    verify(a)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    s = p.add_subparsers(dest="action", required=True)
    q = s.add_parser("export-images")
    q.add_argument("--output", type=Path, required=True)
    q.set_defaults(fn=export)
    q = s.add_parser("fresh")
    q.add_argument("--variant", choices=("ha", "baseline"), required=True)
    q.add_argument("--n4-path-ha", action="store_true", help="enable N4 path failover on a fresh HA deployment")
    q.add_argument("--output", type=Path, required=True)
    q.add_argument("--images", type=Path)
    q.add_argument("--upstream", type=Path)
    q.add_argument("--upstream-commit")
    q.set_defaults(fn=fresh)
    q = s.add_parser("db-repeat")
    q.add_argument("--output", type=Path, required=True)
    q.add_argument("--rounds", type=int, default=5, choices=range(1, 21))
    q.add_argument("--inject", action="store_true")
    q.set_defaults(
        fn=lambda a: db_repeat(a) if a.inject else p.error("DB fault requires --inject")
    )
    q = s.add_parser("verify")
    q.add_argument("--output", type=Path, required=True)
    q.add_argument("--db-rounds", type=int, default=5, choices=range(0, 21))
    q.add_argument("--demo-rounds", type=int, default=5, choices=range(0, 21))
    q.add_argument("--inject", action="store_true")
    q.set_defaults(fn=verify)
    q = s.add_parser("add-ue2")
    q.set_defaults(fn=add_ue)
    q = s.add_parser("accept")
    q.add_argument("--output", type=Path, required=True)
    q.add_argument("--images", type=Path)
    q.add_argument("--inject", action="store_true", required=True)
    q.set_defaults(fn=acceptance, variant="ha", db_rounds=5, demo_rounds=5)
    a = p.parse_args()

    def interrupt(*_):
        raise InterruptedError("Experiment interrupted")

    signal.signal(signal.SIGTERM, interrupt)
    with (HERE / "lab.py").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        a.fn(a)


if __name__ == "__main__":
    main()
