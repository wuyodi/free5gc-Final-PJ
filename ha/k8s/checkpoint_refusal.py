#!/usr/bin/env python3
"""Check actual NF binaries refuse synthetic unsafe state in network-isolated containers."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import uuid
import multi_ue

NODE = "cndifp-ha-control-plane"
CASES = ("missing", "dirty", "malformed", "checksum", "readonly")


def fixture(directory, case):
    directory.mkdir(mode=0o700)
    (directory / "initialized").write_text("1\n")
    if case == "dirty":
        (directory / "dirty").write_text("unfinished\n")
    elif case == "malformed":
        (directory / "checkpoint.json").write_text("{broken")
    elif case == "checksum":
        (directory / "checkpoint.json").write_text('{"Checksum":"wrong","Payload":{},"SHA256":"wrong"}')
    elif case not in ("missing", "readonly"):
        raise ValueError("unknown refusal case")


def measure(result, amf_binary, smf_binary):
    values = json.loads(multi_ue.helm("get", "values", "free5gc-ha", "-o", "json"))
    with tempfile.TemporaryDirectory(prefix="cndifp-refusal-") as temporary:
        root = Path(temporary)
        for nf, binary in (("amf", amf_binary), ("smf", smf_binary)):
            spec = values["workloads"][nf]
            container = spec["containers"][0]
            sources = {v["name"]:v["hostPath"]["path"] for v in spec["volumes"]}
            common = ["--user", str(os.getuid()) + ":" + str(os.getgid()), "--network", "none", "--workdir", "/free5gc", "--entrypoint", "/free5gc/" + nf]
            for env in container["env"]:
                common += ["-e", env["name"] + "=" + env["value"]]
            state_mount = "/ha" if nf == "amf" else "/ha-smf"
            for mount in container["volumeMounts"]:
                destination = mount["mountPath"]
                if destination == state_mount:
                    continue
                if destination == "/free5gc/" + nf:
                    source = binary.resolve()
                else:
                    source = root / (nf + "-" + mount["name"])
                    subprocess.run(["docker", "cp", NODE + ":" + sources[mount["name"]], str(source)], check=True, capture_output=True)
                common += ["-v", str(source) + ":" + destination + ":ro"]
            for case in CASES:
                directory = root / (nf + "-" + case)
                fixture(directory, case)
                name = "cndifp-refusal-" + uuid.uuid4().hex[:12]
                command = ["docker", "run", "--name", name, "--rm", *common, "-v", str(directory) + ":" + state_mount + (":ro" if case == "readonly" else ""),
                           container["image"], *container["args"][1:]]
                timed_out = False
                try:
                    completed = subprocess.run(command, capture_output=True, text=True, timeout=20)
                    output = completed.stdout + completed.stderr
                    code = completed.returncode
                except subprocess.TimeoutExpired:
                    timed_out, output, code = True, "", None
                finally:
                    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
                expected = {"missing":"checkpoint is missing", "dirty":"interrupted" if nf == "amf" else "unfinished transaction",
                            "malformed":"invalid", "checksum":"checksum mismatch", "readonly":"read-only file system"}[case]
                owner_marker = "HA owner acquired" if nf == "amf" else "SMF HA owner ready"
                item = {"exit_code":code, "timed_out":timed_out, "expected_refusal":expected in output,
                        "owner_not_published":owner_marker not in output, "dirty_retained":case != "dirty" or (directory / "dirty").exists()}
                item["passed"] = not timed_out and code not in (None, 0, 125, 126, 127) and item["expected_refusal"] and item["owner_not_published"] and item["dirty_retained"]
                result[nf + "_" + case] = item
                print(nf + " " + case + ": " + str(item["passed"]), flush=True)
    result["passed"] = all(result[nf + "_" + case]["passed"] for nf in ("amf", "smf") for case in CASES)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--amf-binary", type=Path, required=True)
    parser.add_argument("--smf-binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"passed":False, "scope":"actual NF binaries; synthetic isolated state; no network; production checkpoints untouched"}
    with args.output.open("x") as out:
        try:
            measure(result, args.amf_binary, args.smf_binary)
        except Exception as exc:
            result.update(passed=False, error=str(exc))
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
