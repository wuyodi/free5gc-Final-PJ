"""Observe the single lock owner; checkpoint and service readiness are separate gates."""
import takeover as t

CP_OWNER_STATE = r"""
nf=__NF__
test "$(cat /proc/1/comm)" = "$nf" || exit 1
if test "$nf" = amf; then lock=/ha/owner.lock; else lock=/ha-smf/owner.lock; fi
for fd in /proc/1/fd/*; do
    test "$(readlink "$fd")" = "$lock" || continue
    identity=$(stat -Lc '%d:%i' "$fd")
    test "$identity" = "$(stat -Lc '%d:%i' "$lock")" || exit 1
    if grep -Eq '^lock:.*FLOCK.*WRITE 1 ' "/proc/1/fdinfo/${fd##*/}"; then
        echo "owner $identity"
    else
        echo "waiting $identity"
    fi
    exit 0
done
exit 1
"""

RELAY_OWNER_STATE = r"""
test "$(cat /proc/1/comm)" = n2relay || exit 1
service=false
pair=false
identity=
for fd in /proc/1/fd/*; do
    path=$(readlink "$fd")
    case "$path" in /ha-relay/service.lock|/ha-relay/relay-owner.lock) ;; *) continue ;; esac
    inode=$(stat -Lc '%d:%i' "$fd")
    test "$inode" = "$(stat -Lc '%d:%i' "$path")" || exit 1
    held=false
    if grep -Eq '^lock:.*FLOCK.*WRITE 1 ' "/proc/1/fdinfo/${fd##*/}"; then held=true; fi
    if test "$path" = /ha-relay/service.lock; then identity=$inode; service=$held; else pair=$held; fi
done
test -n "$identity" || exit 1
if test "$service" = true; then
    if test "$pair" = true; then echo "owner $identity"; else echo "starting $identity"; fi
elif test "$pair" = false; then echo "waiting $identity"; else exit 1; fi
"""


# Inspect the inherited flock descriptor; startup logs can rotate away.
UPF_OWNER_STATE = r"""
comm=$(cat /proc/1/comm)
for fd in /proc/1/fd/*; do
    [ "$(readlink "$fd")" = /ha-upf/owner.lock ] || continue
    identity=$(stat -Lc '%d:%i' "$fd")
    [ "$identity" = "$(stat -Lc '%d:%i' /ha-upf/owner.lock)" ] || exit 1
    held=false
    if grep -Eq '^lock:.*FLOCK.*WRITE 1 ' "/proc/1/fdinfo/${fd##*/}"; then held=true; fi
    if [ "$comm" = upf ] && [ "$held" = true ]; then echo "owner $identity"; exit 0; fi
    if [ "$comm" = flock ] && [ "$held" = false ]; then echo "waiting $identity"; exit 0; fi
    exit 1
done
exit 1
"""


def owner(nf, split=False):
    info = t.pod(nf)
    kind = "upf" if nf in ("upf", "upf2") else nf
    scripts = {'amf': CP_OWNER_STATE.replace('__NF__', 'amf'), 'smf': CP_OWNER_STATE.replace('__NF__', 'smf'),
               'upf': UPF_OWNER_STATE, 'relay': RELAY_OWNER_STATE}
    script = scripts[kind]
    owners = []
    lock_ids = set()
    slots = [s["name"] for s in info["status"]["containerStatuses"]]
    if not slots or any(slot not in ("active", "backup") for slot in slots):
        raise RuntimeError(nf + " has unexpected owner slots")
    locations = [(nf, info, slot) for slot in slots]
    if split:
        second = t.pod(nf + "-standby")
        if slots != ["active"] or [c["name"] for c in second["status"]["containerStatuses"]] != ["backup"]:
            raise RuntimeError("Unexpected split slots")
        locations.append((nf + "-standby", second, "backup"))
    for name, instance, slot in locations:
        state = t.status(instance, slot)["state"]
        if split and "running" not in state:
            raise RuntimeError("Both split slots must be running")
        if "running" not in state:
            if "waiting" in state or "terminated" in state:
                continue
            raise RuntimeError(nf + " has unknown container state")
        observation = t.run("exec", name + "-0", "-c", slot, "--", "sh", "-ec", script).split()
        roles = ("owner", "waiting", "starting") if kind == "relay" else ("owner", "waiting")
        if len(observation) != 2 or observation[0] not in roles:
            raise RuntimeError("unrecognized NF lock state")
        lock_ids.add(observation[1])
        if observation[0] == "owner":
            owners.append(slot)
    if len(lock_ids) != 1:
        raise RuntimeError("NF slots do not share the same lock inode")
    if len(owners) != 1:
        raise RuntimeError(nf + " does not have exactly one observed owner")
    return owners[0]

