#!/bin/sh
# Local fencing only: both slots must use this wrapper and the same lock inode.
set -eu
echo 'UPF HA waiting for local owner'
exec flock --no-fork --exclusive /ha-upf/owner.lock /bin/sh -ec '
    echo "UPF HA owner acquired"
    # Only the lock holder can claim the service IP and advertise the common MAC.
    if [ -n "${P4_SLOT_IP:-}" ]; then
        case "$P4_SLOT_IP" in 10.204.0.238|10.204.0.239) ;; *) exit 1 ;; esac
        ip link set net1 down
        if ip -4 addr show dev net1 | grep -Fq "inet $P4_SLOT_IP/24 "; then
            ip addr del "$P4_SLOT_IP/24" dev net1
        fi
        ip link set net1 address 02:00:0a:cc:00:08
        ip link set net1 up
        ip addr replace 10.204.0.8/24 dev net1
        # Teach the bridge the new port before PFCP setup.
        /bin/bash -c "echo learn > /dev/udp/10.204.0.1/9"
    fi
    exec /bin/sh /ha-upf-entrypoint.sh "$@"
' sh "$@"
