#!/usr/bin/env bash
set -euo pipefail
cluster=${P4_CLUSTER:-cndifp-ha}
[[ $cluster == cndifp-ha || $cluster == cndifp-p4 ]] || exit 2
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
mkdir -p tools runtime
if [[ ! -x tools/bridge ]]; then
  curl -fsSL --retry 2 --max-time 120 https://github.com/containernetworking/plugins/releases/download/v1.10.0/cni-plugins-linux-amd64-v1.10.0.tgz -o runtime/cni.tgz
  echo 'ce8603d6a1bd448efba5bd6dc44f38dce349f821aa57e1bb354b52628ebf1853  runtime/cni.tgz' | sha256sum -c -
  tar -xOf runtime/cni.tgz ./bridge > tools/bridge
  chmod 755 tools/bridge
fi
echo '65745d266e136acd975423b50f024e2285f9a1e267c1636ea33b987bd196bb51  tools/bridge' | sha256sum -c -
docker cp tools/bridge ${cluster}-control-plane:/opt/cni/bin/bridge
tools/kubectl --kubeconfig runtime/kubeconfig apply -f multus.yaml
tools/kubectl --kubeconfig runtime/kubeconfig -n kube-system rollout status ds/kube-multus-ds --timeout=120s
tools/helm upgrade --install free5gc-ha chart --kubeconfig runtime/kubeconfig --namespace free5gc-ha --create-namespace
