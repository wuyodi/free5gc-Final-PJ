#!/usr/bin/env python3
"""Send a lab PCF callback after SMF takeover; verify committed N4 policy modification."""
import argparse
import copy
import datetime
import json
from pathlib import Path
import urllib.parse
import urllib.request

import smf_allocations as allocations
import smf_takeover as takeover


def identifiers(record):
    f = record["Fields"]
    return [f["Ref"], f["PDUAddress"], f["PDUSessionID"],
            sorted((ip, pc["LocalSEID"], pc["RemoteSEID"]) for ip, pc in f["PFCPContext"].items())]


def measure(result, service):
    before = takeover.smf_checkpoint(service)
    if len(before.get("Sessions") or []) != 1 or not before["Sessions"][0]["PCCRules"]:
        raise RuntimeError("requires one stable session with a PCC rule; no policy update sent")
    original = before["Sessions"][0]
    rule_id = sorted(original["PCCRules"])[0]
    rule = copy.deepcopy(original["PCCRules"][rule_id]["Model"])
    old_precedence = rule.get("precedence", 0)
    if not 0 <= old_precedence < 0xffffffff:
        raise RuntimeError("unsupported precedence; no policy update sent")
    rule["precedence"] = old_precedence + 1
    ref = urllib.parse.quote(original["Fields"]["Ref"], safe="")
    body = json.dumps({"smPolicyDecision": {"pccRules": {rule_id: rule}}}).encode()
    since = datetime.datetime.now(datetime.timezone.utc).isoformat()
    request = urllib.request.Request("http://10.203.0.2:8000/nsmf-callback/v1/sm-policies/" + ref + "/update",
                                     data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=20) as response:
        result["callback_status"] = response.status
    after = allocations.wait_sessions(service, 1)["Sessions"][0]
    result["original_identifiers_preserved"] = identifiers(original) == identifiers(after)
    result["policy_committed"] = after["PCCRules"][rule_id]["Model"]["precedence"] == old_precedence + 1
    result["path_replaced"] = after["PCCRules"][rule_id]["PathID"] != original["PCCRules"][rule_id]["PathID"]
    result["pdr_rules_changed"] = allocations.resource_sets(original)["pdr"] != allocations.resource_sets(after)["pdr"]
    result["ping_after_update"] = "5 packets transmitted, 5 received" in takeover.run(
        "exec", "-T", "ue", "ping", "-n", "-c", "5", "-W", "2", "-I", "uesimtun0", "10.203.0.1")
    ue = takeover.run("logs", "--no-color", "--since", since, "ue")
    result["new_registration_attempts"] = ue.count("Sending Initial Registration")
    result["new_session_establishment_requests"] = ue.count("Sending PDU Session Establishment Request")
    result["passed"] = (result["callback_status"] == 204 and all(result[k] for k in (
        "original_identifiers_preserved", "policy_committed", "path_replaced", "pdr_rules_changed", "ping_after_update"))
        and not result["new_registration_attempts"] and not result["new_session_establishment_requests"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--service", choices=("free5gc-smf", "free5gc-smf-backup"), default="free5gc-smf-backup")
    args = p.parse_args()
    if args.output.exists():
        p.error("preserve previous evidence; choose a new output path")
    result = {"passed": False, "scope": "single VM; synthetic PCF callback changing existing PCC precedence after takeover; N4 modification, not UE-initiated QoS negotiation"}
    try:
        measure(result, args.service)
    except Exception as exc:
        result["error"] = str(exc)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
