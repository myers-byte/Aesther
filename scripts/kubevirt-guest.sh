#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
fail() { echo "kubevirt-guest: $*" >&2; exit 1; }
ISO="${AETHEROS_ISO:-$ROOT/build/images/aetheros-desktop-amd64.iso}"
STORAGE_CLASS="${AETHER_K8S_STORAGE_CLASS:-local-path}"
ACCESS_MODE="${AETHER_K8S_ACCESS_MODE:-ReadWriteOnce}"
PERSISTENCE_GIB="${AETHER_PERSISTENCE_SIZE_GIB:-8}"
UPLOAD_PORT="${AETHER_CDI_UPLOAD_PORT:-18443}"
INSECURE_ARGS=()
case "${AETHER_CDI_INSECURE:-0}" in
  0) ;;
  1) INSECURE_ARGS=(--insecure) ;;
  *) fail "AETHER_CDI_INSECURE must be 0 or 1" ;;
esac
NAMESPACE=aether-vms
VM_NAME=aetheros-desktop
command -v kubectl >/dev/null 2>&1 || fail "kubectl is required"
command -v virtctl >/dev/null 2>&1 || fail "install the matching KubeVirt virtctl client"
command -v mkfs.ext4 >/dev/null 2>&1 || fail "e2fsprogs/mkfs.ext4 is required"
command -v truncate >/dev/null 2>&1 || fail "truncate is required"
command -v sha256sum >/dev/null 2>&1 || fail "sha256sum is required"
[[ -s "$ISO" ]] || fail "AetherOS desktop ISO not found; run make desktop-image first"
[[ -s "$ISO.sha256" ]] || fail "ISO checksum file is missing: $ISO.sha256"
(cd "$(dirname "$ISO")" && sha256sum -c "$(basename "$ISO").sha256") || fail "AetherOS ISO checksum failed"
[[ "$PERSISTENCE_GIB" =~ ^[1-9][0-9]?$ ]] || fail "AETHER_PERSISTENCE_SIZE_GIB must be 1..99"
[[ "$ACCESS_MODE" == "ReadWriteOnce" || "$ACCESS_MODE" == "ReadWriteMany" ]] || fail "AETHER_K8S_ACCESS_MODE must be ReadWriteOnce or ReadWriteMany"
kubectl -n kubevirt wait kv/kubevirt --for=condition=Available --timeout=60s >/dev/null || fail "KubeVirt is not Available"
kubectl -n cdi wait cdi/cdi --for=condition=Available --timeout=60s >/dev/null || fail "CDI is not Available"
kubectl get storageclass "$STORAGE_CLASS" >/dev/null || fail "StorageClass $STORAGE_CLASS does not exist"
kubectl apply -f k8s/kubevirt/namespaces.yaml
kubectl apply -f k8s/kubevirt/vm-network-policy.yaml
TMP="$(mktemp -d)"
PF_PID=""
cleanup() {
  if [[ -n "$PF_PID" ]]; then kill "$PF_PID" 2>/dev/null || true; wait "$PF_PID" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
PERSISTENCE_IMAGE="$TMP/aetheros-persistence.raw"
mkdir -p "$TMP/persistence-root"
printf '/ union\n' > "$TMP/persistence-root/persistence.conf"
truncate -s "${PERSISTENCE_GIB}G" "$PERSISTENCE_IMAGE"
mkfs.ext4 -F -L persistence -d "$TMP/persistence-root" "$PERSISTENCE_IMAGE" >/dev/null
kubectl -n cdi port-forward svc/cdi-uploadproxy "${UPLOAD_PORT}:443" >"$TMP/cdi-port-forward.log" 2>&1 &
PF_PID=$!
ready=0
for _ in $(seq 1 30); do
  if (echo >/dev/tcp/127.0.0.1/"$UPLOAD_PORT") >/dev/null 2>&1; then ready=1; break; fi
  kill -0 "$PF_PID" 2>/dev/null || { cat "$TMP/cdi-port-forward.log" >&2; fail "CDI upload proxy port-forward exited"; }
  sleep 1
done
[[ "$ready" == 1 ]] || fail "CDI upload proxy did not become reachable"
ISO_BYTES="$(stat -c %s "$ISO")"
ISO_SIZE_GIB=$(( (ISO_BYTES + 1073741823) / 1073741824 + 1 ))
ISO_SHA256="$(sha256sum "$ISO" | awk '{print $1}')"
if kubectl -n "$NAMESPACE" get dv aetheros-live-iso >/dev/null 2>&1; then
  existing_sha="$(kubectl -n "$NAMESPACE" get dv aetheros-live-iso -o jsonpath='{.metadata.annotations.aether\.io/source-sha256}')"
  [[ "$existing_sha" == "$ISO_SHA256" ]] || fail "existing ISO DataVolume differs from this ISO; stop the VM and deliberately replace only aetheros-live-iso after backup"
  kubectl -n "$NAMESPACE" wait dv/aetheros-live-iso --for=jsonpath='{.status.phase}'=Succeeded --timeout=600s
  echo "Reusing verified AetherOS ISO DataVolume."
else
  virtctl image-upload dv aetheros-live-iso --namespace="$NAMESPACE" --size="${ISO_SIZE_GIB}Gi" \
    --storage-class="$STORAGE_CLASS" --access-mode="$ACCESS_MODE" \
    --uploadproxy-url="https://localhost:${UPLOAD_PORT}" "${INSECURE_ARGS[@]}" --image-path="$ISO"
  kubectl -n "$NAMESPACE" wait dv/aetheros-live-iso --for=jsonpath='{.status.phase}'=Succeeded --timeout=600s
  kubectl -n "$NAMESPACE" annotate dv aetheros-live-iso "aether.io/source-sha256=$ISO_SHA256" --overwrite
fi
if kubectl -n "$NAMESPACE" get dv aetheros-persistence >/dev/null 2>&1; then
  kubectl -n "$NAMESPACE" wait dv/aetheros-persistence --for=jsonpath='{.status.phase}'=Succeeded --timeout=600s
  echo "Reusing existing persistence DataVolume; guest data is preserved."
else
  virtctl image-upload dv aetheros-persistence --namespace="$NAMESPACE" --size="${PERSISTENCE_GIB}Gi" \
    --storage-class="$STORAGE_CLASS" --access-mode="$ACCESS_MODE" \
    --uploadproxy-url="https://localhost:${UPLOAD_PORT}" "${INSECURE_ARGS[@]}" --image-path="$PERSISTENCE_IMAGE"
  kubectl -n "$NAMESPACE" wait dv/aetheros-persistence --for=jsonpath='{.status.phase}'=Succeeded --timeout=600s
fi
kubectl apply -f k8s/kubevirt/aetheros-vm.yaml
if kubectl -n "$NAMESPACE" get vmi "$VM_NAME" >/dev/null 2>&1; then
  VMI_PHASE="$(kubectl -n "$NAMESPACE" get vmi "$VM_NAME" -o jsonpath='{.status.phase}')"
  [[ "$VMI_PHASE" == "Running" ]] || fail "existing VMI is in phase $VMI_PHASE; inspect it before attempting recovery"
else
  virtctl start "$VM_NAME" --namespace="$NAMESPACE"
fi
kubectl -n "$NAMESPACE" wait "vmi/$VM_NAME" --for=condition=Ready --timeout=600s
echo "AetherOS KubeVirt guest is Ready."
echo "Open its graphical desktop with: virtctl vnc $VM_NAME -n $NAMESPACE"
echo "Open its serial console with: virtctl console $VM_NAME -n $NAMESPACE"
echo "The Debian Live root overlay persists on the aetheros-persistence DataVolume."
