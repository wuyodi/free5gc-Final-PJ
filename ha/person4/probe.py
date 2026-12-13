#!/usr/bin/env python3
"""Observe two synthetic UEs across a normal Pod deletion or owner SIGKILL. No forced deletion."""

import fcntl, argparse, ipaddress, json, re, subprocess, sys, time
from pathlib import Path
import lab

UES = {"ue": "imsi-208930000000001", "ue2": "imsi-208930000000002"}
EVENTS = (
    "Sending Initial Registration",
    "Authentication Request received",
    "Sending PDU Session Establishment Request",
    "Radio link failure detected",
)


def parse_ping(text, expected=300, fault_epoch=None):
    match = re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received", text)
    sent, received = map(int, match.groups()) if match else (None, None)
    pairs = [
        (float(x), int(y))
        for x, y in re.findall(
            r"^\[(\d+(?:\.\d+)?)\].*?icmp_seq=(\d+).*?time[=<]", text, re.M
        )
    ]
    gaps = [(b[0] - a[0]) * 1000 for a, b in zip(pairs, pairs[1:])]
    tail = pairs[-1][1] if pairs else None
    valid = bool(
        sent == expected
        and received == len(pairs)
        and 0 <= received <= expected
        and all(1 <= seq <= expected for _, seq in pairs)
        and all(g >= 0 for g in gaps)
        and len({seq for _, seq in pairs}) == len(pairs)
    )
    bounded = bool(
        valid
        and pairs
        and pairs[0][1] == 1
        and tail == expected
        and (fault_epoch is None or pairs[0][0] < fault_epoch < pairs[-1][0])
    )
    return {
        "valid": valid,
        "sent": sent,
        "received": received,
        "loss_percent": round(100 * (sent - received) / sent, 3) if sent else None,
        "reply_window_bounded": bounded,
        "last_reply_seq": tail,
        "max_reply_gap_ms": round(max(gaps), 3) if gaps and bounded else None,
        "first_post_fault_reply_ms": (
            round(
                (
                    next((p[0] for p in pairs if p[0] >= fault_epoch), fault_epoch)
                    - fault_epoch
                )
                * 1000,
                3,
            )
            if fault_epoch is not None and any(p[0] >= fault_epoch for p in pairs)
            else None
        ),
    }


def session(text):
    ids = re.findall(r"^PDU Session(\d+):\s*$", text, re.M)
    states = re.findall(r"^ state: (\S+)\s*$", text, re.M)
    addresses = re.findall(r"^ address: (\S+)\s*$", text, re.M)
    if (
        len(ids) != 1
        or states != ["PS-ACTIVE"]
        or len(addresses) != 1
        or not 1 <= int(ids[0]) <= 15
    ):
        raise ValueError("Not exactly one active PDU Session")
    return {"id": int(ids[0]), "address": str(ipaddress.IPv4Address(addresses[0]))}


def pod(n):
    return json.loads(lab.kub("get", "pod", n + "-0", "-o", "json"))


def ips(p):
    raw = p["metadata"].get("annotations", {}).get("k8s.v1.cni.cncf.io/network-status", "[]")
    return sorted(
        {
            ip
            for net in json.loads(raw)
            if not net.get("default")
            for ip in net.get("ips", [])
        }
    )


def secondary_mac(p, ip):
    raw = p["metadata"].get("annotations", {}).get("k8s.v1.cni.cncf.io/network-status", "[]")
    return next((n.get("mac") for n in json.loads(raw)
                 if not n.get("default") and ip in n.get("ips", [])), None)


def ready(p):
    statuses = slots(p)
    return bool(
        statuses
        and not p["metadata"].get("deletionTimestamp")
        and set(statuses) == {c["name"] for c in p["spec"]["containers"]}
        and all(c.get("ready") and c.get("containerID") for c in statuses.values())
        and any(
            c["type"] == "Ready" and c["status"] == "True"
            for c in p["status"].get("conditions", [])
        )
    )


def slots(p):
    return {c["name"]: c for c in p.get("status", {}).get("containerStatuses", [])}


def exec_ue(n, *cmd):
    return lab.kub("exec", n + "-0", "--", *cmd)


def current_session(n):
    return session(exec_ue(n, "./nr-cli", UES[n], "-e", "ps-list"))


def sessions():
    return {n: current_session(n) for n in UES}


def final_sessions(initial):
    # One absent session must not invalidate the other UE's observation.
    observed = {}
    for n in UES:
        try:
            observed[n] = current_session(n)
        except (ValueError, subprocess.CalledProcessError):
            observed[n] = None
    return observed["ue"] == initial["ue"], observed["ue2"] is not None


def ping(n, count=3):
    try:
        return f"{count} packets transmitted, {count} received" in exec_ue(
            n,
            "ping",
            "-n",
            "-c",
            str(count),
            "-W",
            "2",
            "-I",
            "uesimtun0",
            "10.204.0.1",
        )
    except subprocess.CalledProcessError as e:
        if e.returncode == 1 and re.search(
            r"packets transmitted, \d+ (?:packets )?received", e.stdout or ""
        ):
            return False
        raise


def wait_until(fn, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            v = fn()
            if v:
                return v
        except (subprocess.CalledProcessError, KeyError, ValueError):
            pass

        time.sleep(1)
    return None


def split_names(split):
    if split == "both":
        return ("upf", "relay")
    return (split,) if split else ()


def slot_name(nf, slot, split):
    return nf + ("-standby" if nf in split_names(split) and slot == "backup" else "")


def split_address(target, slot):
    if target == "relay":
        output = lab.read("docker", "exec", lab.NODE, "ip", "-o", "-4", "addr", "show", "dev", "ha-core")
        return re.findall(r"inet (10\.204\.0\.19)/32\b", output)
    output = lab.kub("exec", slot_name(target, slot, target) + "-0", "-c", slot,
                     "--", "ip", "-4", "addr", "show", "dev", "net1")
    return re.findall(r"inet (10\.204\.0\.8)/24\b", output)


def retained_sockets():
    """Check that both processes hold the same two established SCTP sockets."""
    from n2_partition import associations
    from relay_takeover import SOCKETS

    records = associations(lab.kub("exec", "relay-0", "-c", "active", "--", "cat", "/proc/net/sctp/assocs"))
    inodes = {row[1] for row in records}
    if len(inodes) != 2:
        return None
    for slot in ("active", "backup"):
        fds = lab.kub("exec", slot_name("relay", slot, "relay") + "-0",
                      "-c", slot, "--", "sh", "-ec", SOCKETS)
        if not inodes <= set(re.findall(r"socket:\[(\d+)\]", fds)):
            return None
    return records


def check_versions(prov, variant):
    # Full stack provenance, not just a target binary; validate all core NF mounts.
    split = prov.get("split_target")
    names = set(lab.NF)
    for nf in split_names(split):
        for slot in ("active", "backup"):
            item = pod(slot_name(nf, slot, split))
            if not ready(item) or set(slots(item)) != {slot}:
                raise RuntimeError("Split slot unavailable: " + slot)
            if bool(item["spec"].get("hostNetwork")) != (nf == "relay"):
                raise RuntimeError("Unexpected network isolation for " + slot)
    actual = {}
    for n in sorted(names):
        name = n
        p = pod(name)
        if not ready(p):
            raise RuntimeError("NF not ready: " + name)
        expected = (
            {"active", "backup"}
            if variant == "ha" and n in ("amf", "smf", "upf")
            else {"active"}
        )
        if {c["name"] for c in p["spec"]["containers"]} != ({"active"} if n in split_names(split) else expected):
            raise RuntimeError("Unexpected layout: " + name)
        actual[n] = {}
        for slot in sorted(expected):
            value = lab.kub(
                "exec", slot_name(name, slot, split) + "-0", "-c", slot, "--", "sha256sum", "./" + n
            ).split()[0]
            if value != prov["binary_sha256"][n]:
                raise RuntimeError("Binary hash mismatch: " + name + "/" + slot)
            actual[n][slot] = value
    # DB and relay topology are also distinct features of this A/B comparison.
    names = {
        x["metadata"]["name"]
        for x in json.loads(lab.kub("get", "statefulsets", "-o", "json"))["items"]
    }
    wanted = set(lab.NF) | {"db", "ue", "ue2", "webui", "gnb"}
    if variant == "ha":
        wanted |= {"db2", "db3", "relay"}
    wanted.update(n + "-standby" for n in split_names(split))
    if names != wanted:
        raise RuntimeError("Unexpected trial topology")
    if variant == "ha":
        from ha_ownership import owner

        for n in ("amf", "smf", "upf", "relay"):
            owner(n, split=n in split_names(split))
    if variant == "ha":
        for slot in ("active", "backup"):
            if (
                lab.kub(
                    "exec", slot_name("relay", slot, split) + "-0", "-c", slot, "--", "sha256sum", "/free5gc/n2relay"
                ).split()[0]
                != prov["relay_sha256"]
            ):
                raise RuntimeError("Relay binary mismatch")
    return actual


def observed_owner(target, split=False):
    from ha_ownership import owner

    try:
        return owner(target, split=True) if split else owner(target)
    except RuntimeError:
        return None


def measure(a, r, out):
    prov = json.loads(a.provenance.read_text())
    if prov != lab.owned(None) or prov["variant"] not in ("ha", "baseline"):
        raise RuntimeError("Unowned deployment")
    variant = prov["variant"]
    r["variant"] = variant
    if a.fault == "pod" and variant != "ha":
        raise RuntimeError("Pod suite requires HA")
    if any((lab.MARK.parent / n).exists() for n in ("case-used", "verification-used")):
        raise RuntimeError("Case already consumed this deployment")
    r["provenance"] = prov
    live_uid = json.loads(lab.kub("get", "namespace", "free5gc-ha", "-o", "json"))[
        "metadata"
    ]["uid"]
    if live_uid != prov.get("lab_uid"):
        raise RuntimeError("Provenance does not match this deployment namespace")
    r["live_binary_hashes"] = check_versions(prov, variant)
    if a.target == "relay" and variant != "ha":
        raise RuntimeError("Relay is HA-only")

    initial = sessions()
    if len({s["address"] for s in initial.values()}) != 2 or not all(
        ping(n) for n in UES
    ):
        raise RuntimeError("Baseline traffic/identity gate failed; no fault injected")
    before = pod(a.target)
    uid = before["metadata"]["uid"]
    split = prov.get("split_target")
    if split == "both":
        if a.target not in ("amf", "smf", "upf", "relay") or a.fault != "pod" or variant != "ha":
            raise RuntimeError("Combined layout requires an HA Pod case")
        split = a.target if a.target in split_names(split) else None
    if split and (a.target != split or a.fault != "pod" or variant != "ha"):
        raise RuntimeError("Split lab requires its matching whole-Pod case")
    addr = split_address(split, "active") if split else ips(before)
    if addr != [
        "10.204.0."
        + {"amf": "18", "smf": "2", "upf": "8", "upf2": "9", "relay": "19"}[a.target]
    ] or not ready(before):
        raise RuntimeError("Expected ready target with exactly one secondary IP")
    allpods = json.loads(lab.kub("get", "pods", "-o", "json"))["items"]
    peer_uids = {
        p["metadata"]["name"]: p["metadata"]["uid"]
        for p in allpods
        if p["metadata"]["name"] != a.target + "-0"
        and p["metadata"]["name"].endswith("-0")
    }
    sys.path.insert(0, str(lab.K8))
    import takeover as t

    active = "active"
    if split:
        if observed_owner(split, True) != "active":
            raise RuntimeError("Refusing to delete a non-owner Pod")
        if split == "relay":
            r["sockets_before"] = wait_until(retained_sockets, 10)
            if not r["sockets_before"]:
                raise RuntimeError("Relay standby did not retain both sockets")
    elif "backup" in slots(before):
        from ha_ownership import owner

        active = owner(a.target)
    victim = slots(before)[active]
    r.update(
        initial_sessions=initial,
        endpoint_before=addr,
        mac_before=secondary_mac(before, addr[0]),
        pod_uid_before=uid,
        owner_before=active,
        peer_uids=peer_uids,
    )
    if a.fault == "none" and a.inject:
        raise RuntimeError("Unexpected control injection")
    if variant == "ha":
        t.snapshot(2)
    if not {"ue-0", "ue2-0", "gnb-0"} <= peer_uids.keys():
        raise RuntimeError("Missing peer evidence")
    peer_containers = {
        p["metadata"]["name"]: {k: v.get("containerID") for k, v in slots(p).items()}
        for p in allpods
        if p["metadata"]["name"] in peer_uids
    }
    lab.dump(
        lab.MARK.parent / "case-used",
        {"uid": prov["lab_uid"], "target": a.target, "fault": a.fault},
    )
    since = lab.stamp()
    processes = {}
    files = {}
    epoch = None
    try:
        for n in UES:
            files[n] = (out / f"{n}.ping.txt").open("w")
            processes[n] = subprocess.Popen(
                lab.K
                + [
                    "exec",
                    n + "-0",
                    "--",
                    "ping",
                    "-D",
                    "-n",
                    "-c",
                    "300",
                    "-i",
                    ".1",
                    "-W",
                    "2",
                    "-I",
                    "uesimtun0",
                    "10.204.0.1",
                ],
                stdout=files[n],
                stderr=subprocess.STDOUT,
                text=True,
            )

        def started():
            return all(
                len(
                    re.findall(
                        r"icmp_seq=\d+.*time[=<]", (out / f"{n}.ping.txt").read_text()
                    )
                )
                >= 5
                for n in UES
            )

        if not wait_until(started, 6):
            raise RuntimeError("No confirmed pre-fault replies from both UEs")
        if pod(a.target)["metadata"]["uid"] != uid:
            raise RuntimeError("Target changed before injection")
        if any(p.poll() is not None for p in processes.values()):
            raise RuntimeError("Probe exited early; no fault injected")
        if split and observed_owner(split, True) != "active":
            raise RuntimeError("Split owner changed before injection")
        if a.inject:
            epoch = time.time()
            r["fault_at_epoch"] = epoch
            r["fault_attempted"] = True
            if a.fault == "pod":
                # Graceful K8s deletion only; no --force; endpoint restoration != socket preservation.
                lab.run(
                    *lab.K, "delete", "pod", a.target + "-0", "--wait=false", timeout=30
                )
            else:
                t.kill_container(victim)
            r["fault_command_ok"] = True
        deadline = time.monotonic() + 50
        for p in processes.values():
            p.wait(timeout=max(1, deadline - time.monotonic()))
    finally:
        for p in processes.values():
            if p.poll() is None:
                p.kill()
                p.wait(timeout=5)
        for f in files.values():
            f.close()
        r["traffic"] = {
            n: parse_ping((out / f"{n}.ping.txt").read_text(), fault_epoch=epoch)
            for n in files
        }

    def recovered():
        p = pod(a.target)
        changed = (
            p["metadata"]["uid"] != uid
            if a.fault == "pod"
            else (
                slots(p).get(active, {}).get("containerID") != victim.get("containerID")
                if a.fault == "container"
                else p["metadata"]["uid"] == uid
                and slots(p).get(active, {}).get("containerID")
                == victim.get("containerID")
            )
        )
        return (
            p
            if changed
            and ready(p)
            and (a.fault == "pod" or p["metadata"]["uid"] == uid)
            else None
        )

    after = wait_until(recovered, 90)
    r["target_ready"] = bool(after)
    r["pod_uid_after"] = after["metadata"]["uid"] if after else None
    if split and after:
        r["endpoint_after"] = split_address(split, "backup")
    else:
        r["endpoint_after"] = ips(after) if after else []
    r["mac_after"] = secondary_mac(after, addr[0]) if after else None
    r["same_fixed_ip"] = r["endpoint_after"] == addr
    r["endpoint_reachable"] = False
    if after and r["same_fixed_ip"]:
        # gNB peer to secondary IP, independent of UE user-plane continuity.
        try:
            r["endpoint_reachable"] = bool(
                re.search(
                    r"3 packets transmitted, 3 (?:packets )?received",
                    lab.kub(
                        "exec",
                        "gnb-0",
                        "--",
                        "ping",
                        "-n",
                        "-c",
                        "3",
                        "-W",
                        "2",
                        addr[0],
                    ),
                )
            )
        except subprocess.CalledProcessError as e:
            if e.returncode != 1:
                raise
    peers = {
        p["metadata"]["name"]: p
        for p in json.loads(lab.kub("get", "pods", "-o", "json"))["items"]
    }
    r["peer_uids_after"] = {
        n: p["metadata"]["uid"] for n, p in peers.items() if n in peer_uids
    }
    r["peers_preserved"] = r["peer_uids_after"] == peer_uids
    r["peer_containers_preserved"] = all(
        n in peers
        and {k: v.get("containerID") for k, v in slots(peers[n]).items()} == ids
        for n, ids in peer_containers.items()
    )
    current = peers.get(a.target + "-0")
    r["container_before"] = victim["containerID"]
    r["container_after"] = slots(current or {}).get(active, {}).get("containerID")
    r["fault_injected"] = bool(
        r.get("fault_command_ok")
        and (
            (
                a.fault == "pod"
                and (
                    not current
                    or current["metadata"]["uid"] != uid
                    or current["metadata"].get("deletionTimestamp")
                )
            )
            or (
                a.fault == "container"
                and current
                and current["metadata"]["uid"] == uid
                and slots(current).get(active, {}).get("restartCount", 0)
                > victim["restartCount"]
            )
        )
    )
    if variant == "ha" and after:
        r["owner_after"] = wait_until(lambda: observed_owner(a.target, bool(split)), 12)
        if split == "relay":
            r["sockets_after"] = wait_until(retained_sockets, 10)
            r["socket_pair_preserved"] = r["sockets_before"] == r["sockets_after"]
    logs = {n: lab.kub("logs", n + "-0", "--since-time", since) for n in UES}
    r["unexpected_events"] = {n: {e: logs[n].count(e) for e in EVENTS} for n in UES}
    try:
        r["sessions_preserved"] = sessions() == initial
    except (ValueError, subprocess.CalledProcessError):
        r["sessions_preserved"] = False
    # Intentional replacement after continuity observation, never mixed with fault events.
    r["release"] = {"command_received": False, "replacement_established": False}
    r["final_ping"] = {}
    r["other_session_preserved"] = False
    release_since = lab.stamp()
    try:
        exec_ue(
            "ue2",
            "./nr-cli",
            UES["ue2"],
            "-e",
            "ps-release " + str(initial["ue2"]["id"]),
        )

        def release_check():
            log = lab.kub("logs", "ue2-0", "--since-time", release_since)
            r["release"].update(
                command_received="PDU Session Release Command received" in log,
                replacement_established="PDU Session establishment is successful"
                in log,
            )
            return all(r["release"].values())

        wait_until(release_check, 25)
    except subprocess.CalledProcessError as e:
        r["release"]["command_error"] = str(e)
    for n in UES:
        try:
            r["final_ping"][n] = ping(n, 5)
        except subprocess.CalledProcessError:
            r["final_ping"][n] = False
    r["other_session_preserved"], r["replacement_session_active"] = final_sessions(initial)
    r["completed"] = bool(
        set(r["traffic"]) == set(UES)
        and all(v["valid"] for v in r["traffic"].values())
        and (a.fault == "none" or r["fault_injected"])
    )
    if variant == "ha":
        try:
            t.snapshot(2)
            r["checkpoint_ready"] = True
        except (RuntimeError, subprocess.CalledProcessError, ValueError) as exc:
            r["checkpoint_error"] = str(exc)
            r["checkpoint_ready"] = False
    r["endpoint_passed"] = bool(
        after
        and r["same_fixed_ip"]
        and r["endpoint_reachable"]
        and r["peers_preserved"]
    )
    r["service_passed"] = bool(
        r["completed"]
        and r["endpoint_passed"]
        and r["peer_containers_preserved"]
        and (not split or r.get("owner_after") == "backup")
        and (split != "relay" or r.get("socket_pair_preserved"))
        and (variant != "ha" or (r.get("owner_after") and r.get("checkpoint_ready")))
        and r["sessions_preserved"]
        and not any(
            v for counts in r["unexpected_events"].values() for v in counts.values()
        )
        and all(
            v["reply_window_bounded"]
            and v["max_reply_gap_ms"] is not None
            and v["max_reply_gap_ms"] < 1000
            and (a.fault != "none" or v["received"] == 300)
            for v in r["traffic"].values()
        )
        and r["release"]["command_received"]
        and r["release"]["replacement_established"]
        and all(r["final_ping"].values())
        and r["other_session_preserved"]
        and r["replacement_session_active"]
    )
    r["passed"] = r["service_passed"]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--provenance", type=Path, required=True)
    p.add_argument("--target", choices=("amf", "smf", "upf", "relay"), required=True)
    p.add_argument("--fault", choices=("none", "container", "pod"), required=True)
    p.add_argument("--round", type=int, required=True, choices=range(1, 101))
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--inject", action="store_true")
    a = p.parse_args(argv)
    if a.fault != "none" and not a.inject:
        p.error("Explicit --inject required")
    if a.fault == "none" and a.inject:
        p.error("Control must not inject fault")
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    r = {
        "completed": False,
        "passed": False,
        "fault_injected": False,
        "fault": a.fault,
        "target": a.target,
        "round": a.round,
        "started": lab.stamp(),
        "scope": "single-node lab; normal Pod deletion or container SIGKILL; reply gaps are not protocol failover latency",
    }
    try:
        sys.path.insert(0, str(lab.K8))
        import takeover as t

        with t.smf.fault.SchedulingMonitor() as monitor:
            measure(a, r, out)
        r["scheduling"] = monitor.data
        if monitor.data["max_sample_gap_ms"] >= 1000 or monitor.data["clock_steps"]:
            r.update(
                completed=False,
                passed=False,
                error="Host scheduling gap or wall clock step; observation unreliable",
            )
    except Exception as e:
        r.update(error=str(e), passed=False, completed=False)
    finally:
        if not r["completed"]:
            r["service_passed"] = False
        r["finished"] = lab.stamp()
        lab.dump(out / "result.json", r)
    print(
        json.dumps(
            {
                k: v
                for k, v in r.items()
                if k not in ("provenance", "live_binary_hashes", "peer_uids")
            },
            indent=2,
        )
    )
    raise SystemExit(0 if r["passed"] else 1)


if __name__ == "__main__":
    with (lab.HERE / "lab.py").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
