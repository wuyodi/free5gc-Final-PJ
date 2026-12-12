#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
compose=(docker compose -f compose.yaml -f n2-relay.yaml -f amf-ha.yaml)
case "${2:-}" in
  "") ;;
  release) compose+=(-f amf-release.yaml) ;;
  upf) compose+=(-f amf-release.yaml -f upf-restoration.yaml) ;;
  database) compose+=(-f amf-release.yaml -f db-replica.yaml) ;;
  sequence) compose+=(-f amf-release.yaml -f pfcp-sequence.yaml) ;;
  smf) compose+=(-f amf-release.yaml -f smf-ha.yaml) ;;
  integrated) compose+=(-f amf-release.yaml -f upf-restoration.yaml -f smf-ha.yaml -f db-replica.yaml -f integrated.yaml) ;;
  reply-loss) compose+=(-f amf-release.yaml -f smf-reply-loss.yaml) ;;
  *) echo "Unknown HA mode: ${2}" >&2; exit 2 ;;
esac
case "${1:-}" in
  reset)
    [[ -x ../../bin/amf-ha ]] || { echo "Build bin/amf-ha first" >&2; exit 1; }
    if [[ "${2:-}" == "reply-loss" && ! -x ../../bin/smf-reply-loss-lab ]]; then
      echo "Build bin/smf-reply-loss-lab with make smf-reply-loss-lab first" >&2
      exit 1
    fi
    bash prepare.sh
    if [[ "${2:-}" == "upf" || "${2:-}" == "integrated" ]]; then
      python3 -c 'from pathlib import Path; s=Path("config/smfCfg.yaml").read_text(); assert s.count("  pfcp:")==1; Path("../runtime/upf-restoration-smf.yaml").write_text(s.replace("  pfcp:", "  pfcp:\n    heartbeatInterval: 200ms\n    retransTimeout: 100ms\n    assocFailRetryInterval: 200ms #"))'
    fi
    if [[ "${2:-}" == "database" || "${2:-}" == "integrated" ]]; then
      python3 db_replica.py prepare
    fi
    mkdir -p ../runtime/amf-state
    chmod 700 ../runtime/amf-state
    if [[ "${2:-}" == "smf" || "${2:-}" == "integrated" ]]; then
      mkdir -p ../runtime/smf-state
      chmod 700 ../runtime/smf-state
    fi
    if [[ "${2:-}" == "sequence" ]]; then
      mkdir -p ../runtime/pfcp-sequence
      chmod 700 ../runtime/pfcp-sequence
    fi
    "${compose[@]}" --profile ue down --remove-orphans
    # Explicit fresh experiment: all previous UE/PFCP state is discarded together.
    # Use the pinned runtime to remove root-owned state after both AMFs have stopped.
    "${compose[@]}" up -d amf-endpoint
    "${compose[@]}" run --rm --no-deps -T --entrypoint /bin/sh free5gc-amf -c \
      'rm -f /ha/checkpoint.json /ha/dirty /ha/.checkpoint-*'
    if [[ "${2:-}" == "smf" || "${2:-}" == "integrated" ]]; then
      "${compose[@]}" up -d smf-endpoint
      "${compose[@]}" run --rm --no-deps -T --entrypoint /bin/sh free5gc-smf -c \
        'rm -f /ha-smf/checkpoint.json /ha-smf/dirty /ha-smf/initialized /ha-smf/.ha-*'
    fi
    if [[ "${2:-}" == "database" || "${2:-}" == "integrated" ]]; then
      "${compose[@]}" up -d db db2 db3
      python3 db_replica.py init
    fi
    "${compose[@]}" up -d --wait --wait-timeout 90
    "${compose[@]}" run --rm -T seed
    "${compose[@]}" --profile ue up -d ue
    bash ./lab.sh check
    ;;
  down)
    "${compose[@]}" --profile ue down --remove-orphans
    ;;
  *)
    echo "Usage: $0 {reset|down} [release|reply-loss|database|upf|sequence|smf|integrated]" >&2
    exit 2
    ;;
esac
