#!/usr/bin/env bash
set -euo pipefail

# Prefer pinned submodules in a fresh clone; keep sibling checkouts as a local-lab fallback.
project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
workspace_dir=$(dirname -- "$project_dir")
names=(amf smf upf nrf)
sources=(amf-Final-PJ smf go-upf nrf-Final-PJ)

if [[ $# == 1 && $1 == --all ]]; then
    for nf in ausf udm udr pcf nssf chf; do
        names+=("$nf")
        sources+=("$(basename -- "$project_dir")/NFs/$nf")
    done
elif [[ $# != 0 ]]; then
    echo "Usage: $0 [--all]" >&2
    exit 2
fi

for i in "${!names[@]}"; do
    submodule="$project_dir/NFs/${names[$i]}"
    if [[ -f "$submodule/go.mod" && -d "$submodule/cmd" ]]; then
        sources[$i]="$submodule"
    else
        sources[$i]="$workspace_dir/${sources[$i]}"
    fi
done

for source in "${sources[@]}"; do
    if [[ ! -f "$source/go.mod" || ! -d "$source/cmd" ]]; then
        echo "Missing source checkout: $source" >&2
        exit 1
    fi
done

mkdir -p "$project_dir/bin"
for i in "${!names[@]}"; do
    echo "Building ${names[$i]} from ${sources[$i]}"
    (
        cd -- "${sources[$i]}"
        CGO_ENABLED=0 go build -mod=readonly -o "$project_dir/bin/${names[$i]}" ./cmd
    )
done
