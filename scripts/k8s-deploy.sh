#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
fail() { echo "k8s-deploy: $*" >&2; exit 1; }
command -v kubectl >/dev/null 2>&1 || fail "kubectl is required"
command -v openssl >/dev/null 2>&1 || fail "openssl is required to generate internal TLS credentials"
command -v base64 >/dev/null 2>&1 || fail "base64 is required to read the internal CA Secret"
[[ "${AETHER_ROTATE_INTERNAL_CA:-0}" == "0" || "${AETHER_ROTATE_INTERNAL_CA:-0}" == "1" ]] || fail "AETHER_ROTATE_INTERNAL_CA must be 0 or 1"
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
build_and_import aether-nats:local ./nats
build_and_import aether-cpu-worker:local ./workers/cpu
build_and_import aether-agent:local ./agents
"${KUBECTL[@]}" create namespace aether-system --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
secret_file="$TMP/operator-token"
nats_secret_file="$TMP/nats-token"
if [[ "${AETHER_ROTATE_INTERNAL_CA:-0}" == "1" ]] || ! "${KUBECTL[@]}" -n aether-system get secret aether-internal-ca >/dev/null 2>&1; then
  openssl ecparam -name prime256v1 -genkey -noout -out "$TMP/ca.key"
  openssl req -x509 -new -key "$TMP/ca.key" -sha256 -days 3650 -out "$TMP/ca.crt" -subj "/CN=AETHER K3s internal CA" -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign"
  "${KUBECTL[@]}" -n aether-system create secret generic aether-internal-ca --from-file=ca.crt="$TMP/ca.crt" --from-file=ca.key="$TMP/ca.key" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
else
  "${KUBECTL[@]}" -n aether-system get secret aether-internal-ca -o go-template='{{index .data "ca.crt"}}' | base64 -d > "$TMP/ca.crt"
  "${KUBECTL[@]}" -n aether-system get secret aether-internal-ca -o go-template='{{index .data "ca.key"}}' | base64 -d > "$TMP/ca.key"
  openssl x509 -checkend 86400 -noout -in "$TMP/ca.crt" || fail "stored internal CA expires within 24 hours; deliberately rotate it"
  cert_pub="$(openssl x509 -in "$TMP/ca.crt" -pubkey -noout | openssl pkey -pubin -outform DER | sha256sum | awk '{print $1}')"
  key_pub="$(openssl pkey -in "$TMP/ca.key" -pubout -outform DER | sha256sum | awk '{print $1}')"
  [[ "$cert_pub" == "$key_pub" ]] || fail "stored internal CA certificate and private key do not match"
fi
openssl x509 -in "$TMP/ca.crt" -noout -text | grep -q "CA:TRUE" || fail "stored internal CA is not a CA certificate"
openssl ecparam -name prime256v1 -genkey -noout -out "$TMP/control.key"
openssl req -new -key "$TMP/control.key" -out "$TMP/control.csr" -subj "/CN=control-center.aether-system.svc"
printf '%s\n' 'subjectAltName=DNS:control-center,DNS:control-center.aether-system.svc,DNS:control-center.aether-system.svc.cluster.local,DNS:localhost,IP:127.0.0.1' 'extendedKeyUsage=serverAuth' 'keyUsage=critical,digitalSignature,keyEncipherment' 'basicConstraints=critical,CA:FALSE' > "$TMP/control.ext"
openssl x509 -req -in "$TMP/control.csr" -CA "$TMP/ca.crt" -CAkey "$TMP/ca.key" -CAcreateserial -out "$TMP/control.crt" -days 397 -sha256 -extfile "$TMP/control.ext"
openssl ecparam -name prime256v1 -genkey -noout -out "$TMP/nats.key"
openssl req -new -key "$TMP/nats.key" -out "$TMP/nats.csr" -subj "/CN=nats.aether-system.svc"
printf '%s\n' 'subjectAltName=DNS:nats,DNS:nats.aether-system.svc,DNS:nats.aether-system.svc.cluster.local' 'extendedKeyUsage=serverAuth' 'keyUsage=critical,digitalSignature,keyEncipherment' 'basicConstraints=critical,CA:FALSE' > "$TMP/nats.ext"
openssl x509 -req -in "$TMP/nats.csr" -CA "$TMP/ca.crt" -CAkey "$TMP/ca.key" -CAcreateserial -out "$TMP/nats.crt" -days 397 -sha256 -extfile "$TMP/nats.ext"
NATS_AUTH_TOKEN="a$(od -An -N32 -tx1 /dev/urandom | tr -d "[:space:]")"
[[ "$NATS_AUTH_TOKEN" =~ ^a[0-9a-f]{64}$ ]] || fail "failed to generate a NATS authentication token"
printf %s "$AETHER_OPERATOR_TOKEN" > "$secret_file"
printf %s "$NATS_AUTH_TOKEN" > "$nats_secret_file"
"${KUBECTL[@]}" -n aether-system create secret generic aether-operator \
  --from-file=token="$secret_file" \
  --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
"${KUBECTL[@]}" -n aether-system create secret generic aether-nats --from-file=token="$nats_secret_file" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
"${KUBECTL[@]}" -n aether-system create secret generic aether-control-tls --from-file=ca.crt="$TMP/ca.crt" --from-file=tls.crt="$TMP/control.crt" --from-file=tls.key="$TMP/control.key" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
"${KUBECTL[@]}" -n aether-system create secret generic aether-nats-tls --from-file=tls.crt="$TMP/nats.crt" --from-file=tls.key="$TMP/nats.key" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
"${KUBECTL[@]}" -n aether-system create secret generic aether-nats-ca --from-file=ca.crt="$TMP/ca.crt" --dry-run=client -o yaml | "${KUBECTL[@]}" apply -f -
"${KUBECTL[@]}" apply -k k8s/base
"${KUBECTL[@]}" apply -k k8s/operator
"${KUBECTL[@]}" -n aether-system rollout restart statefulset/nats
"${KUBECTL[@]}" -n aether-system rollout status statefulset/nats --timeout=180s
"${KUBECTL[@]}" -n aether-system rollout restart deployment/control-center deployment/cpu-worker deployment/agent-orchestrator deployment/aether-operator
"${KUBECTL[@]}" -n aether-system rollout status deployment/control-center --timeout=180s
"${KUBECTL[@]}" -n aether-system rollout status deployment/cpu-worker --timeout=180s
"${KUBECTL[@]}" -n aether-system rollout status deployment/agent-orchestrator --timeout=180s
"${KUBECTL[@]}" -n aether-system rollout status deployment/aether-operator --timeout=180s
echo "AETHER Kubernetes workloads are ready."
echo "Control Center is cluster-internal: https://control-center.aether-system.svc.cluster.local:8787"
echo "Internal CA is stored in Secret aether-control-tls; see docs/KUBERNETES.md to export and trust it."
echo "No Ingress or public LoadBalancer was created. Use an operator-managed access path."
