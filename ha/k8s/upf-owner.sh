#!/bin/sh
# Local fencing only: both slots must use this wrapper and the same lock inode.
set -eu
echo 'UPF HA waiting for local owner'
exec flock --no-fork --exclusive /ha-upf/owner.lock /bin/sh -ec '
    echo "UPF HA owner acquired"
    exec /bin/sh /ha-upf-entrypoint.sh "$@"
' sh "$@"
