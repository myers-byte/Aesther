#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
fail() { echo "k8s-deploy: $*" >&2; exit 1; }
command -v kubectl >/dev/null 2>&1 || fail "kubectl is required"
command -v buildah >/dev/null 2>&1 || command -v docker >/dev/null 2>&1 || fail "Buildah or Docker is required for local image builds"
command -v k3s >/dev/null 2>&1 || fail "K3s is required; target is a self-hosted K3s node"
[[ -n "${AETHER_OPERATOR_TOKEN:-}" ]] || fail "set AETHER_OPERATOR_TOKEN to a unique high-entropy secret"
(( ${#AETHER_OPERATOR_TOKEN} >= 32 )) || fail "AETHER_OPERATOR_TOKEN must contain at least 32 characters"
[[ -f k8s/base/kustomization.yaml ]] || fail "run from the repository root"
KUBECTL=(kubectl)
if [[ -n "${KUBECONFIG:-}" ]]; then
  KUBECTL+=(--kubeconfig "$KUBECONFIG")
elif [[ -r /etc/rancher/k3s/k3s.yaml ]]; then
  KUBECTL+=(--kubeconfig /etc/rancher/k3s/k3s.yaml)
fi
"${KUBECTL[@]}" cluster-info >/dev/null || fail "Kubernetes API is not reachable"
"${KUBECTL[@]}" get nodes -o wide
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
build_and_import() {
  local image="$1" context="$2" archive="$TMP/${image//[:\/]/_}.tar"
  if command -v buildah >/dev/null 2>&1; then
    buildah bud -t "$image" "$context"
    buildah push "$image" "docker-archive:$archive"
  else
    docker build -t "$image" "$context"
    docker save -o "$archive" "$image"
  fi
  if [[ "${EUID}" -eq 0 ]]; then
    k3s ctr images import "$archive"
  else
    sudo k3s ctr images import "$archive"
  fi
}
build_and_import aether-control:local .
build_and_import aether-cpu-worker:local ./workers/cpu
build_and_import aether-agent:local ./agents
"${KUBECTL[@]}" create namespace aether-system --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
secret_file="$TMP/operator-token"
nats_secret_file="$TMP/nats-token"
NATS_AUTH_TOKEN="$(od -An -N32 -tx1 /dev/urandom | tr -d "[:space:]")"
[[ "$NATS_AUTH_TOKEN" =~ ^[0-9a-f]{64}$ ]] || fail "failed to generate a NATS authentication token"
printf %s "$AETHER_OPERATOR_TOKEN" > "$secret_file"
printf %s "$NATS_AUTH_TOKEN" > "$nats_secret_file"
"${KUBECTL[@]}" -n aether-system create secret generic aether-operator \
  --from-file=token="$secret_file" \
  --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
"${KUBECTL[@]}" -n aether-system create secret generic aether-nats --from-file=token="$nats_secret_file" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
"${KUBECTL[@]}" apply -k k8s/base
"${KUBECTL[@]}" -n aether-system rollout restart statefulset/nats
"${KUBECTL[@]}" -n aether-system rollout status statefulset/nats --timeout=180s
"${KUBECTL[@]}" -n aether-system rollout restart deployment/control-center deployment/cpu-worker deployment/agent-orchestrator
"${KUBECTL[@]}" -n aether-system rollout status deployment/control-center --timeout=180s
"${KUBECTL[@]}" -n aether-system rollout status deployment/cpu-worker --timeout=180s
"${KUBECTL[@]}" -n aether-system rollout status deployment/agent-orchestrator --timeout=180s
echo "AETHER Kubernetes workloads are ready."
echo "Control Center is cluster-internal: http://control-center.aether-system.svc.cluster.local:8787"
echo "No Ingress or public LoadBalancer was created. Use an operator-managed access path."
