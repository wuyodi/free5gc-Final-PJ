#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
umask 077
mkdir -p ../runtime/cert
# Local test identities only; never reuse these certificates outside this lab.
for nf in root nrf amf ausf smf upf nssf pcf udm udr chf; do
    if [[ ! -s ../runtime/cert/$nf.pem || ! -s ../runtime/cert/$nf.key ]]; then
        openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
            -subj "/CN=cndifp-lab-$nf" \
            -keyout "../runtime/cert/$nf.key" -out "../runtime/cert/$nf.pem" 2>/dev/null
    fi
done
