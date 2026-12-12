#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
compose=(docker compose -f compose.yaml -f n2-relay.yaml)
case "${1:-}" in
  up)
    for nf in amf smf upf nrf ausf udm udr pcf nssf chf n2relay; do
      [[ -x ../../bin/$nf ]] || { echo "Missing bin/$nf; run make local-lab first" >&2; exit 1; }
    done
    [[ -d /sys/module/gtp5g && -c /dev/net/tun ]] || {
      echo "This lab requires loaded gtp5g and /dev/net/tun" >&2; exit 1;
    }
    bash prepare.sh
    "${compose[@]}" --profile ue down
    "${compose[@]}" up -d --wait --wait-timeout 90
    # Only the synthetic lab subscription is installed; no host ports are published.
    "${compose[@]}" run --rm -T seed
    "${compose[@]}" --profile ue up -d ue
    bash ./lab.sh check
    ;;
  check)
    ready=false
    for ((attempt=0; attempt<30; attempt++)); do
      if "${compose[@]}" exec -T ue ip -4 addr show dev uesimtun0 2>/dev/null | grep -q 'inet 10.60.'; then
        ready=true
        break
      fi
      sleep 1
    done
    "$ready" || { echo "UE PDU session not ready" >&2; exit 1; }
    ping_status=0
    result=$("${compose[@]}" exec -T ue ping -n -c 5 -W 2 -I uesimtun0 10.203.0.1) || ping_status=$?
    printf "%s\n" "$result"
    ((ping_status == 0)) || exit "$ping_status"
    grep -q "5 packets transmitted, 5 received" <<< "$result"
    ;;
  down)
    "${compose[@]}" --profile ue down
    ;;
  *)
    echo "Usage: $0 {up|check|down}" >&2
    exit 2
    ;;
esac
