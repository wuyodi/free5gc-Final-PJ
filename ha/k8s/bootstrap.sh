#!/usr/bin/env bash
# Single-node development cluster only; no changes to the default kubeconfig.
set -euo pipefail
cluster=${P4_CLUSTER:-cndifp-ha}
[[ $cluster == cndifp-ha || $cluster == cndifp-p4 ]] || exit 2
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
umask 077
mkdir -p tools runtime
if [[ ! -x tools/kind ]]; then
  curl -fsSL --retry 2 --max-time 120 https://github.com/kubernetes-sigs/kind/releases/download/v0.31.0/kind-linux-amd64 -o runtime/kind.download
  echo 'eb244cbafcc157dff60cf68693c14c9a75c4e6e6fedaf9cd71c58117cb93e3fa  runtime/kind.download' | sha256sum -c -
  chmod 755 runtime/kind.download
  mv runtime/kind.download tools/kind
fi
echo 'eb244cbafcc157dff60cf68693c14c9a75c4e6e6fedaf9cd71c58117cb93e3fa  tools/kind' | sha256sum -c -
if [[ ! -x tools/helm ]]; then
  curl -fsSL --retry 2 --max-time 120 https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz -o runtime/helm.tar.gz
  echo '6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656  runtime/helm.tar.gz' | sha256sum -c -
  tar -xOf runtime/helm.tar.gz linux-amd64/helm > tools/helm
  chmod 755 tools/helm
fi
echo 'aa3a2a5e06dce2711845f61255956373a7360ab3ce4f961e164d15d4e5485d5a  tools/helm' | sha256sum -c -
tools/helm version --short
# An existing cluster is inspected, never implicitly deleted or recreated.
if ! tools/kind get clusters | rg -Fxq ${cluster}; then
  tools/kind create cluster --name ${cluster} --config kind.yaml --kubeconfig runtime/kubeconfig --wait 180s
else
  [[ $cluster != cndifp-p4 ]] || { echo "Refusing to reuse Person 4 cluster" >&2; exit 1; }
  tools/kind export kubeconfig --name ${cluster} --kubeconfig runtime/kubeconfig
fi
docker cp ${cluster}-control-plane:/usr/bin/kubectl tools/kubectl
chmod 600 runtime/kubeconfig
tools/kubectl --kubeconfig runtime/kubeconfig wait --for=condition=Ready node/${cluster}-control-plane --timeout=180s
tools/kubectl --kubeconfig runtime/kubeconfig get pods -A
