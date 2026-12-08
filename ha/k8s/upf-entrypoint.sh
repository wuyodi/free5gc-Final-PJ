#!/bin/sh
# The caller must own the local lock or ensure the previous UPF has exited.
set -eu
if ip link show dev upfgtp >/dev/null 2>&1; then
    if ! ip -o link show type gtp5g | grep -Eq '^[0-9]+: upfgtp(@[^:]+)?:'; then
        echo 'Refusing to remove upfgtp: it is not a gtp5g interface' >&2
        exit 1
    fi
    ip link delete dev upfgtp
fi
exec "$@"
