#!/usr/bin/env python3
"""Generate a balanced A/B run plan and aggregate only real saved measurements."""

import math, re, lab, datetime
import argparse, csv, json, statistics, collections
from pathlib import Path

TARGETS = ("amf", "smf", "upf")


def plan(rounds):
    rows = []
    for i in range(1, rounds + 1):
        for j, target in enumerate(TARGETS):
            variants = ("baseline", "ha") if (i + j) % 2 else ("ha", "baseline")
            for fault in ("none", "container"):
                for variant in variants:
                    rows.append(
                        {
                            "round": i,
                            "target": target,
                            "fault": fault,
                            "variant": variant,
                            "run_id": f"r{i:02}-{target}-{fault}-{variant}",
                        }
                    )
    return rows


def csvwrite(path, rows, fields):
    with path.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore",lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def metric_rows(results):
    rows = []
    for r in results:
        for ue, m in r.get("traffic", {}).items():
            rows.append(
                dict(
                    round=r.get("round"),
                    target=r.get("target"),
                    fault=r.get("fault"),
                    variant=r.get("variant"),
                    ue=ue,
                    completed=r.get("completed"),
                    passed=r.get("passed"),
                    endpoint_passed=r.get("endpoint_passed"),
                    **{
                        k: m.get(k)
                        for k in (
                            "sent",
                            "received",
                            "loss_percent",
                            "reply_window_bounded",
                            "max_reply_gap_ms",
                            "first_post_fault_reply_ms",
                        )
                    },
                    source=r.get("_source"),
                )
            )
    return rows


def groups(results):
    buckets = collections.defaultdict(list)
    for r in results:
        buckets[(r.get("target"), r.get("fault"), r.get("variant"))].append(r)
    out = []
    for (target, fault, variant), rs in sorted(
        buckets.items(), key=lambda x: tuple(str(v) for v in x[0])
    ):
        complete = [r for r in rs if r.get("completed") and not r.get("error")]
        traffic = [m for r in complete for m in r.get("traffic", {}).values()]
        gaps = [
            m["max_reply_gap_ms"]
            for m in traffic
            if m.get("reply_window_bounded") and m.get("max_reply_gap_ms") is not None
        ]
        sent = sum(m.get("sent") or 0 for m in traffic)
        recv = sum(m.get("received") or 0 for m in traffic)
        out.append(
            dict(
                target=target,
                fault=fault,
                variant=variant,
                attempted=len(rs),
                completed=len(complete),
                passed=sum(bool(r.get("passed")) for r in complete),
                endpoint_passed=sum(bool(r.get("endpoint_passed")) for r in complete),
                sent=sent,
                received=recv,
                loss_percent=round((sent - recv) / sent * 100, 3) if sent else None,
                unbounded=sum(not m.get("reply_window_bounded") for m in traffic),
                bounded_gap_median_ms=(
                    round(statistics.median(gaps), 3) if gaps else None
                ),
                bounded_gap_max_ms=max(gaps) if gaps else None,
            )
        )
    return out


def db_valid(r, ue=True):
    voters = {"db:27017", "db2:27017", "db3:27017"}
    for key, primary in [
        ("members_before", str(r.get("primary_before")) + ":27017"),
        ("members_after", None),
    ]:
        members = r.get(key, [])
        if (
            {m.get("name") for m in members} != voters
            or sorted(m.get("state", 0) for m in members) != [1, 2, 2]
            or any(m.get("health") != 1 for m in members)
        ):
            return False
        if primary and not any(
            m["name"] == primary and m["state"] == 1 for m in members
        ):
            return False
    if not all(
        r.get(k) is True
        for k in (
            "passed",
            "all_members_restored",
            "resumed",
            "primary_still_paused",
            "pause_confirmed",
            "majority_read_back",
        )
    ):
        return False
    if ue and (
        not r.get("ue_before")
        or not r.get("ue_after")
        or r["ue_before"] == r["ue_after"]
        or not r.get("existing_session_ping")
        or not r.get("fresh_ue_ping")
        or r.get("unplanned_registration") != 0
        or r.get("unplanned_session_establishment") != 0
    ):
        return False
    start = r.get("fault_at_epoch_ms")
    if not isinstance(start, (int, float)) or r.get("primary_after") not in voters - {
        r["primary_before"] + ":27017"
    }:
        return False
    return any(
        p.get("ok")
        and p.get("read_back")
        and p.get("primary") == r["primary_after"]
        and start < p.get("written", 0) <= p.get("at", 0)
        and round(p["written"] - start, 3) == r.get("observed_write_recovery_ms")
        and round(p["at"] - start, 3) == r.get("observed_readback_ms")
        for p in r.get("client_probes", [])
    )


def db_summary(db, ue=True):
    rounds = db.get("rounds", [])
    valid = [r for r in rounds if db_valid(r, ue)]
    times = [r["fault_at_epoch_ms"] for r in valid]
    result = {
        "scope": "Kubernetes + UE" if ue else "Docker only",
        "expected": db.get("expected_rounds"),
        "attempted": len(rounds),
        "passed": len(valid),
        "all_passed": db.get("passed") is True
        and len(valid) == len(rounds) == db.get("expected_rounds")
        and len(valid) > 0
        and times == sorted(set(times))
        and [r.get("round") for r in valid] == list(range(1, len(valid) + 1)),
    }
    for key, prefix in [
        ("observed_write_recovery_ms", ""),
        ("observed_readback_ms", "read_"),
    ]:
        values = [r[key] for r in valid]
        for fn in (min, statistics.median, max):
            result[prefix + fn.__name__ + "_ms"] = fn(values) if values else None
    return result


def split_pass_evidence(r, target):
    if target == "both":
        if r.get("fault") != "pod" or r.get("variant") != "ha":
            return False
        for name in ("relay-standby-0", "upf-standby-0"):
            uid = r.get("peer_uids", {}).get(name)
            if not uid or r.get("peer_uids_after", {}).get(name) != uid:
                return False
        target = r.get("target")
        if target in ("amf", "smf"):
            return bool(r.get("checkpoint_ready") and r.get("replacement_session_active"))
    if target not in ("relay", "upf") or target != r.get("target") or r.get("fault") != "pod":
        return False
    if r.get("owner_before") != "active" or r.get("owner_after") != "backup":
        return False
    standby = target + "-standby-0"
    uid = r.get("peer_uids", {}).get(standby)
    if not uid or uid != r.get("peer_uids_after", {}).get(standby):
        return False
    if target == "relay":
        before = r.get("sockets_before")
        if not (r.get("socket_pair_preserved") and isinstance(before, list)
                and len(before) == 2 and before == r.get("sockets_after")):
            return False
    return bool(r.get("checkpoint_ready") and r.get("replacement_session_active"))


def clean_ue_events(events):
    return (
        isinstance(events, dict)
        and set(events) == {"ue", "ue2"}
        and all(isinstance(counts, dict) and counts
                and all(type(v) is int and v == 0 for v in counts.values())
                for counts in events.values())
    )


def observation(r):
    prov = r.get("provenance", {})
    if (
        r.get("completed") is not True
        or type(r.get("passed")) is not bool
        or r.get("service_passed") is not r.get("passed")
        or r.get("error")
        or r.get("variant") != prov.get("variant")
        or r.get("variant") not in ("ha", "baseline")
    ):
        return False
    if r.get("fault_injected") is not (r.get("fault") != "none"):
        return False
    if r.get("fault") == "container" and (
        not r.get("container_before")
        or r.get("container_before") == r.get("container_after")
    ):
        return False
    if r.get("fault") == "none" and (
        not r.get("container_before")
        or r.get("container_before") != r.get("container_after")
    ):
        return False
    if r.get("fault") == "pod" and (
        not r.get("pod_uid_before") or r.get("pod_uid_before") == r.get("pod_uid_after")
    ):
        return False
    if r.get("scheduling", {}).get("clock_steps"):
        return False
    if not 0 <= r.get("scheduling", {}).get("max_sample_gap_ms", float("inf")) < 1000:
        return False
    if set(r.get("traffic", {})) != {"ue", "ue2"}:
        return False
    for m in r["traffic"].values():
        if (
            m.get("valid") is not True
            or m.get("sent") != 300
            or type(m.get("received")) != int
            or not 0 <= m["received"] <= 300
        ):
            return False
        if m.get("loss_percent") != round((300 - m["received"]) * 100 / 300, 3):
            return False
        if r["fault"] == "none" and m["received"] != 300:
            return False
        if m.get("reply_window_bounded"):
            if (
                not isinstance(m.get("max_reply_gap_ms"), (float, int))
                or not math.isfinite(m["max_reply_gap_ms"])
                or m["max_reply_gap_ms"] < 0
            ):
                return False
        elif m.get("max_reply_gap_ms") is not None:
            return False
    for k, n in [("binary_sha256", 64), ("nf_commits", 40)]:
        hashes = prov.get(k, {})
        if set(hashes) != set(lab.NF) or not all(
            re.fullmatch("[a-f0-9]{%d}" % n, v) for v in hashes.values()
        ):
            return False
    for n, digest in prov["binary_sha256"].items():
        slots = r.get("live_binary_hashes", {}).get(n, {})
        required = (
            {"active", "backup"}
            if r["variant"] == "ha" and n in TARGETS
            else {"active"}
        )
        if set(slots) != required or set(slots.values()) != {digest}:
            return False
    if r.get("passed") is True and prov.get("split_target"):
        if not split_pass_evidence(r, prov["split_target"]):
            return False
    if r.get("passed") is True and (
        not r.get("endpoint_passed")
        # Early probe versions recorded replacement only in release.
        or r.get("replacement_session_active", True) is not True
        or not clean_ue_events(r.get("unexpected_events"))
        or not r.get("sessions_preserved")
        or not r.get("peer_containers_preserved")
        or not r.get("other_session_preserved")
        or not all(r.get("final_ping", {}).get(u) for u in ("ue", "ue2"))
        or not all(
            r.get("release", {}).get(k)
            for k in ("command_received", "replacement_established")
        )
        or any(
            not m.get("reply_window_bounded") or m["max_reply_gap_ms"] >= 1000
            for m in r["traffic"].values()
        )
    ):
        return False
    return bool(prov.get("payload_sha256") and prov.get("lab_uid"))


def verify_design(rs, rounds, patched=False):
    expected = {
        (r["round"], r["target"], r["fault"], r["variant"]) for r in plan(rounds)
    }
    actual = collections.Counter(
        (r.get("round"), r.get("target"), r.get("fault"), r.get("variant"))
        for r in rs
        if r.get("fault") in ("none", "container")
    )
    valid = {k for k, v in actual.items() if v == 1}
    errors = []
    if expected - valid:
        errors.append(f"Missing or duplicate planned cases: {len(expected-valid)}")
    if set(actual) - expected:
        errors.append(f"Unexpected cases: {len(set(actual)-expected)}")
    # Preserve raw failed results and mark incomplete controls; no selection of successful reruns.
    if any(
        not r.get("completed") or r.get("error")
        for r in rs
        if r.get("fault") in ("none", "container")
    ):
        errors.append(
            "One or more measurement attempts incomplete; do not claim completed A/B"
        )
    if any(r.get("passed") is not True for r in rs if r.get("fault") == "none"):
        errors.append("One or more no-fault controls failed")
    ab = [r for r in rs if r.get("fault") in ("none", "container")]
    provs = [r.get("provenance", {}) for r in ab]
    if patched:
        if any(p.get("patched_ab") is not True or p.get("ftp_control") is not True
               or p.get("split_target") for p in provs):
            errors.append("Mixed or missing patched comparison provenance")
        for variant in ("baseline", "ha"):
            subset = [p for p in provs if p.get("variant") == variant]
            keys = ["staged_chf_sha256", "chf_patch_sha256"]
            if variant == "baseline":
                keys.extend(["original_chf_sha256", "patched_cgf_source_sha256"])
                if any(p.get("original_chf_sha256") == p.get("binary_sha256", {}).get("chf") for p in subset):
                    errors.append("Baseline CHF unchanged")
            for key in keys:
                if subset and (len({p.get(key) for p in subset}) != 1 or not subset[0].get(key)):
                    errors.append("Inconsistent patched evidence: " + key)
        if len({p.get("network_cache_sha256") for p in provs}) > 1:
            errors.append("Mixed network caches")
    elif any(p.get("ftp_control") or p.get("patched_ab") for p in provs):
        errors.append("Diagnostic CHF build with FTP enabled; excluded from formal A/B")
    if any(p.get("diagnostic_no_ftp") for p in provs):
        errors.append("Diagnostic run with FTP export disabled; excluded from formal A/B")
    if ab:
        if any(not observation(r) for r in ab):
            errors.append(
                "Missing or inconsistent measurement, fault or binary evidence"
            )
        try:
            actual_order = [
                (r["round"], r["target"], r["fault"], r["variant"])
                for r in sorted(
                    ab, key=lambda x: datetime.datetime.fromisoformat(x["started"])
                )
            ]
            if actual_order != [
                (r["round"], r["target"], r["fault"], r["variant"])
                for r in plan(rounds)[:len(actual_order)]
            ]:
                errors.append("Cases did not follow planned alternating order")
        except (KeyError, TypeError, ValueError):
            errors.append("Missing case timestamps")
        for field in ("lab_uid", "node_uid", "docker_node"):
            uids = [p.get(field) for p in provs]
            if not all(isinstance(uid, str) and uid for uid in uids) or len(set(uids)) != len(uids):
                errors.append(f"Fresh deployment identity missing or reused: {field}")
        for k in (
            "project_commit",
            "runtime_image_ids",
            "kernel",
            "gtp5g",
            "go",
            "cpu_count",
            "memory_bytes",
            "os",
            "tools_sha256",
            "config_sha256",
            "kind_sha256",
            "multus_sha256",
        ):
            vals = {json.dumps(p.get(k), sort_keys=True) for p in provs}
            if len(vals) != 1 or not all(p.get(k) for p in provs):
                errors.append("Environment mismatch or missing: " + k)
        for v in ("baseline", "ha"):
            ps = [p for p in provs if p.get("variant") == v]
            if not ps:
                continue
            for k in (
                ("nf_commits", "binary_sha256", "chf_patch_sha256", "relay_sha256")
                if v == "ha"
                else ("nf_commits", "binary_sha256")
            ):
                if len({json.dumps(p.get(k), sort_keys=True) for p in ps}) != 1 or any(
                    not p.get(k) for p in ps
                ):
                    errors.append(v + " version mismatch: " + k)
            if v == "baseline" and (
                len({p.get("upstream_superproject") for p in ps}) != 1
                or not all(p.get("upstream_superproject") for p in ps)
            ):
                errors.append("Baseline upstream pin missing/mixed")
    return errors


def chart(path, summary):
    from html import escape

    selected = [
        r
        for r in summary
        if r["fault"] == "container" and r["loss_percent"] is not None
    ]
    height = max(140, 75 + 38 * len(selected))
    width = 760
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="18" y="28" font-family="sans-serif" font-size="18" font-weight="bold">Measured packet loss — container fault</text>',
    ]
    if not selected:
        out.append(
            '<text x="18" y="72" font-family="sans-serif" font-size="14">No live measurements available.</text>'
        )
    for i, r in enumerate(selected):
        y = 50 + i * 38
        name = escape(str(r["target"]) + " / " + str(r["variant"]))
        v = r["loss_percent"]
        color = "#64748b" if r["variant"] == "baseline" else "#147d76"
        out.extend(
            [
                f'<text x="18" y="{y+16}" font-family="sans-serif" font-size="13">{name}</text>',
                f'<rect x="170" y="{y}" width="480" height="22" fill="#e5e7eb"/>',
                f'<rect x="170" y="{y}" width="{max(0,min(480,v*4.8))}" height="22" fill="{color}"/>',
                f'<text x="660" y="{y+16}" font-family="sans-serif" font-size="13">{v:.3f}%</text>',
            ]
        )
    out.append("</svg>")
    path.write_text("\n".join(out))


def db_chart(path, rows):
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{100+len(rows)*38}">',
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="sans-serif" fill="#173544"><text x="18" y="27" font-size="18">Majority write and verified readback (seconds)</text>',
    ]
    if not rows:
        svg.append('<text x="18" y="64">No verified samples</text>')
    for i, r in enumerate(rows):
        y = 58 + i * 38
        w = r["observed_write_recovery_ms"] / 1000
        b = r["observed_readback_ms"] / 1000
        scale = 370 / max(1, max(x["observed_readback_ms"] for x in rows) / 1000)
        svg.append(
            f'<text x="18" y="{y}">{r["scope"]} #{r["round"]}</text><rect x="205" y="{y-14}" width="{b*scale}" height="18" fill="#238477"/><text x="590" y="{y}">{w:.3f} / {b:.3f} s</text>'
        )
    path.write_text("".join(svg) + "</g></svg>")


def valid_ftp_control(data):
    counts = data.get("exports_by_ue")
    return (
        data.get("passed") is True
        and isinstance(counts, dict)
        and set(counts) == {"ue", "ue2"}
        and all(type(n) is int and n > 0 for n in counts.values())
        and data.get("successful_exports") == sum(counts.values())
        and data.get("http_503") == data.get("transfer_errors") == 0
    )


def generate(a):
    if not a.input.is_dir():
        raise ValueError("Input directory missing")
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rs = []
    dbs = []
    issues = []
    points = []

    def load(p):
        try:
            data = json.loads(p.read_text())
            if isinstance(data, dict):
                return data
        except (ValueError, OSError):
            pass
        issues.append("Unreadable evidence: " + str(p.relative_to(a.input.resolve())))
        return {}

    for p in sorted(a.input.resolve().rglob("result.json")):
        r = load(p)
        if not all(k in r for k in ("round", "target", "fault")):
            issues.append("Missing case fields: " + p.parent.name)
            continue
        r["_source"] = str(p.relative_to(a.input.resolve()))
        if not observation(r):
            r.update(completed=False, passed=False)
        rs.append(r)
    for p in sorted(
        [
            *a.input.resolve().rglob("summary.json"),
            *a.input.resolve().rglob("db-only.json"),
        ]
    ):
        r = load(p)
        if "expected_rounds" in r and isinstance(r.get("rounds"), list):
            ue = p.name != "db-only.json"
            row = {"source": str(p.relative_to(a.input.resolve())), **db_summary(r, ue)}
            dbs.append(row)
            for trial in r["rounds"]:
                points.append(
                    dict(
                        trial,
                        scope=row["scope"],
                        source=row["source"],
                        validated=db_valid(trial, ue),
                    )
                )
    patched = getattr(a, "patched_ab", False)
    diagnostics = []
    formal = []
    for r in rs:
        prov = r.get("provenance", {})
        split = prov.get("split_target")
        if patched:
            if not prov.get("patched_ab"):
                issues.append("Unexpected non-comparison result: " + r["_source"])
                continue
            probe_path = Path(r["_source"]).parent
            if probe_path.name != "probe":
                issues.append("Expected case/probe/result.json: " + r["_source"])
                continue
            ftp = load(a.input.resolve() / probe_path.parent / "ftp.json")
            if r["fault"] == "none" and not valid_ftp_control(ftp):
                issues.append("Control missing successful FTP evidence: " + r["_source"])
            formal.append(r)
        elif split or prov.get("ftp_control") or prov.get("diagnostic_no_ftp") or prov.get("patched_ab"):
            diagnostics.append(dict(
                source=r["_source"], variant=r.get("variant"),
                mode=("Separate Pods: " + split if split else
                      "FTP enabled, patched CHF" if prov.get("ftp_control") else "FTP disabled"),
                service=r.get("passed"), completed=r.get("completed"),
            ))
        else:
            formal.append(r)
    rs = formal
    errors = issues + verify_design(rs, a.rounds, patched=patched)
    detail = metric_rows(rs)
    summary = groups(rs)
    csvwrite(
        out / "samples.csv",
        detail,
        [
            "round",
            "target",
            "fault",
            "variant",
            "ue",
            "completed",
            "passed",
            "endpoint_passed",
            "sent",
            "received",
            "loss_percent",
            "reply_window_bounded",
            "max_reply_gap_ms",
            "first_post_fault_reply_ms",
            "source",
        ],
    )
    csvwrite(
        out / "groups.csv",
        summary,
        [
            "target",
            "fault",
            "variant",
            "attempted",
            "completed",
            "passed",
            "endpoint_passed",
            "sent",
            "received",
            "loss_percent",
            "unbounded",
            "bounded_gap_median_ms",
            "bounded_gap_max_ms",
        ],
    )
    csvwrite(
        out / "db.csv",
        dbs,
        [
            "source",
            "scope",
            "expected",
            "attempted",
            "passed",
            "min_ms",
            "median_ms",
            "max_ms",
            "read_min_ms",
            "read_median_ms",
            "read_max_ms",
            "all_passed",
        ],
    )
    csvwrite(
        out / "db-rounds.csv",
        points,
        [
            "scope",
            "source",
            "round",
            "primary_before",
            "primary_after",
            "validated",
            "observed_write_recovery_ms",
            "observed_readback_ms",
            "resumed",
            "all_members_restored",
            "existing_session_ping",
            "fresh_ue_ping",
        ],
    )
    db_chart(out / "db.svg", [p for p in points if p["validated"]])
    status = {
        "planned_ab_cases": len(plan(a.rounds)),
        "measurement_results": len(rs),
        "diagnostics": diagnostics,
        "ab_complete": not patched and not errors,
        "patched_ab_complete": patched and not errors,
        "patched_ab": patched,
        "blockers": errors,
        "database": dbs,
    }
    status["deployment_attempts"] = [
        {"path": str(p.relative_to(a.input.resolve())), **load(p)}
        for p in sorted(a.input.resolve().rglob("fresh.json"))
    ]
    status["k8s_db_five_passed"] = any(
        r["scope"] == "Kubernetes + UE" and r["expected"] == 5 and r["all_passed"]
        for r in dbs
    )
    status["pod_targets"] = {
        n: [
            {
                "completed": r["completed"],
                "endpoint": r.get("endpoint_passed"),
                "service": r["passed"],
            }
            for r in rs
            if r["fault"] == "pod" and r["target"] == n
        ]
        for n in (*TARGETS, "relay")
    }
    (out / "status.json").write_text(json.dumps(status, indent=2) + "\n")
    chart(out / "packet-loss.svg", summary)

    def show(x):
        return "—" if x is None else str(x)

    lines = [
        "# Person 4 — CHF 修補版 A/B（基準組 CHF 已修改，FTP 開啟）" if patched else "# Person 4 — 實驗結果",
        "",
        f"實際讀取 {len(rs)} 份 NF 探測結果；預計 A/B {len(plan(a.rounds))} 組。",
        "",
        f'**{"修補版比較" if patched else "完整 A/B 驗收"}：{"完成" if not errors else "尚未完成"}**',
        "",
        *["- " + e for e in errors],
        "",
    ]
    if diagnostics:
        lines += [
            "## 診斷結果（獨立列示，未計入 A/B）", "",
            *[f"- {d['mode']} / {d['variant']} / service={d['service']} / {d['source']}"
              for d in diagnostics], "",
        ]
    lines += [
        "## NF 結果",
        "",
        "![實測丟包率](packet-loss.svg)",
        "",
        "| NF | Fault | Variant | 完成/嘗試 | 服務通過 | 端點通過 | 收/送 | 丟包率 % | 未恢復樣本 | 有界最大回覆間隔 ms |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in summary:
        lines.append(
            f"| {r['target']} | {r['fault']} | {r['variant']} | {r['completed']}/{r['attempted']} | {r['passed']} | {r['endpoint_passed']} | {r['received']}/{r['sent']} | {show(r['loss_percent'])} | {r['unbounded']} | {show(r['bounded_gap_max_ms'])} |"
        )
    lines += [
        "",
        "## DB 選主",
        "",
        "![DB](db.svg)",
        "",
        "Docker only 未包含 UE 與 Kubernetes。下表為 majority 寫入時間，讀回另見 db.csv。",
        "",
        "| 來源 | 通過/預定 | 最小 ms | 中位 ms | 最大 ms |",
        "|---|---|---|---|---|",
    ]
    for r in dbs:
        lines.append(
            f"| {r['scope']} {r['source']} | {r['passed']}/{r['expected']} | {show(r['min_ms'])} | {show(r['median_ms'])} | {show(r['max_ms'])} |"
        )
    lines += ["", "## 部署紀錄", ""]
    for item in status["deployment_attempts"]:
        lines.append(
            f"- {item['path']} — {item.get('error','passed' if item.get('passed') else 'incomplete')}"
        )
    lines += [
        "",
        "## 解讀限制",
        "",
        "未恢復樣本的 gap 留空，不以故障前回覆冒充恢復。",
        "有界回覆間隔不是精確協定 failover latency；成功率分母為已完成測試，未完成測試另外揭露。",
        "整套 A/B 比較涵蓋十個 NF binary、DB 拓樸及 N2 relay 的差異；不能歸因於單一機制。",
        "未執行試驗不能填成 0 或通過。",
        "",
    ]
    (out / "REPORT.md").write_text("\n".join(lines))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    s = p.add_subparsers(dest="action", required=True)
    q = s.add_parser("plan")
    q.add_argument("--rounds", type=int, default=5, choices=range(1, 21))
    q.add_argument("--output", type=Path, required=True)
    q = s.add_parser("report")
    q.add_argument("--rounds", type=int, default=5, choices=range(1, 21))
    q.add_argument("--patched-ab", action="store_true")
    q.add_argument("--input", type=Path, required=True)
    q.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.action == "plan":
        csvwrite(
            a.output, plan(a.rounds), ["round", "target", "fault", "variant", "run_id"]
        )
    else:
        generate(a)


if __name__ == "__main__":
    main()
