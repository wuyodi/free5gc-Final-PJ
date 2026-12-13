"""Opt-in, single-kind-node experiment. The replacement Pod returns as standby."""
import copy
import json


def configure(payload, target):
    path = payload / "values.json"
    values = json.loads(path.read_text())
    for nf in (("upf", "relay") if target == "both" else (target,)):
        _configure_one(values, nf)
    values["splitTarget"] = target
    path.write_text(json.dumps(values, indent=2))


def _configure_one(values, target):
    workers = values["workloads"]
    nets = values["networks"]
    if target not in ("relay", "upf") or target + "-standby" in workers:
        raise ValueError("Expected an unsplit relay or UPF")
    primary = workers[target]
    active, backup = primary["containers"]
    if [active["name"], backup["name"]] != ["active", "backup"]:
        raise ValueError("Unexpected slot names")
    standby = copy.deepcopy(primary)
    primary["containers"] = [active]
    standby["containers"] = [backup]
    workers[target + "-standby"] = standby
    if target == "relay":
        if nets.pop(target) != "10.204.0.19":
            raise ValueError("Unexpected relay address")
        # Both retained SCTP descriptors must outlive the old Pod's namespace.
        for spec in (primary, standby):
            spec["hostNetwork"] = True
    else:
        if nets[target] != "10.204.0.8" or {"10.204.0.238", "10.204.0.239"} & set(nets.values()):
            raise ValueError("Unexpected or occupied UPF addresses")
        for name, slot, host in ((target, active, "238"), (target + "-standby", backup, "239")):
            nets[name] = "10.204.0." + host
            slot.setdefault("env", []).append({"name": "P4_SLOT_IP", "value": nets[name]})
