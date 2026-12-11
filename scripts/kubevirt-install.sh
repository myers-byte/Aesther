#!/usr/bin/env bash
set -Eeuo pipefail
KUBEVIRT_VERSION="v1.10.0"
CDI_VERSION="v1.67.0"
fail() { echo "kubevirt-install: $*" >&2; exit 1; }
command -v kubectl >/dev/null 2>&1 || fail "kubectl is required"
command -v k3s >/dev/null 2>&1 || fail "this supported profile requires a self-hosted K3s cluster"
command -v python3 >/dev/null 2>&1 || fail "python3 is required for Kubernetes version checks"
command -v curl >/dev/null 2>&1 || fail "curl is required to fetch pinned upstream release assets"
command -v sha256sum >/dev/null 2>&1 || fail "sha256sum is required to verify upstream release assets"
[[ "$(uname -m)" == "x86_64" ]] || fail "AetherOS guest profile currently requires an x86_64 KVM host"
grep -Eq '(^| )(vmx|svm)( |$)' /proc/cpuinfo || fail "CPU virtualization extension (vmx/svm) is not exposed to this host"
command -v modprobe >/dev/null 2>&1 || fail "modprobe is required to verify/load the host KVM modules"
modprobe kvm || fail "cannot load the KVM kernel module"
if grep -Eq '(^| )vmx( |$)' /proc/cpuinfo; then
  modprobe kvm_intel || fail "CPU exposes VT-x but the kvm_intel module could not be loaded"
else
  modprobe kvm_amd || fail "CPU exposes AMD-V but the kvm_amd module could not be loaded"
fi
[[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]] || fail "/dev/kvm is not accessible after loading the host KVM modules; refusing to enable emulation as a production substitute"
K8S_VERSION="$(kubectl version -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["serverVersion"]["gitVersion"])')"
python3 - "$K8S_VERSION" <<'PY'
import re, sys
match = re.match(r"^v1\.(\d+)\.", sys.argv[1])
if not match or not 35 <= int(match.group(1)) <= 37:
    raise SystemExit("KubeVirt v1.10.0 supports Kubernetes 1.35–1.37; detected " + sys.argv[1])
PY
kubectl get nodes -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); bad=[n["metadata"]["name"] for n in d["items"] if not any(c["type"]=="Ready" and c["status"]=="True" for c in n.get("status",{}).get("conditions",[]))]; arch=[n["metadata"]["name"] for n in d["items"] if n.get("status",{}).get("nodeInfo",{}).get("architecture")!="amd64"]; sys.exit("K3s nodes not Ready: "+",".join(bad) if bad else ("AetherOS KubeVirt profile requires amd64 nodes: "+",".join(arch) if arch else 0))'
kubectl apply -f k8s/kubevirt/namespaces.yaml
kubectl -n aether-system get serviceaccount aether-control >/dev/null || fail "deploy the AETHER Kubernetes base first (make k8s-deploy)"
kubectl apply -f k8s/kubevirt/aether-control-rbac.yaml
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fetch_verified() {
  local url="$1" digest="$2" output="$3"
  curl --fail --location --silent --show-error --retry 3 "$url" -o "$output"
  printf '%s  %s\n' "$digest" "$output" | sha256sum --check --status || fail "SHA-256 verification failed for $output"
}
fetch_verified "https://github.com/kubevirt/kubevirt/releases/download/${KUBEVIRT_VERSION}/kubevirt-operator.yaml" "ad36ebf8aab206c538e1746e9ac295cb7ac473489dc27b99a6225a17915e9bf2" "$TMP/kubevirt-operator.yaml"
fetch_verified "https://github.com/kubevirt/kubevirt/releases/download/${KUBEVIRT_VERSION}/kubevirt-cr.yaml" "43106136dbce3312bdbfdeae612aacafc6c12da518d233f90645b4685d84a2af" "$TMP/kubevirt-cr.yaml"
kubectl apply --server-side -f "$TMP/kubevirt-operator.yaml"
kubectl apply --server-side -f "$TMP/kubevirt-cr.yaml"
kubectl apply -f k8s/kubevirt/kubevirt-cr.yaml
kubectl -n kubevirt wait kv/kubevirt --for=condition=Available --timeout=900s
for attempt in $(seq 1 60); do
  if kubectl get nodes -l kubevirt.io/schedulable=true --no-headers 2>/dev/null | grep -q .; then break; fi
  sleep 5
done
kubectl get nodes -l kubevirt.io/schedulable=true --no-headers | grep -q . || fail "KubeVirt reports no schedulable KVM nodes; check virt-handler, /dev/kvm and node virtualization support"

fetch_verified "https://github.com/kubevirt/containerized-data-importer/releases/download/${CDI_VERSION}/cdi-operator.yaml" "9f21aa1a6fca9fa4f4aa57f41e5c762f039bd65645206fbc20f691ff23ae8703" "$TMP/cdi-operator.yaml"
fetch_verified "https://github.com/kubevirt/containerized-data-importer/releases/download/${CDI_VERSION}/cdi-cr.yaml" "a497f90de608c1df26f9ee4095289373f17132d74a2042ca03e00c17c964f8a7" "$TMP/cdi-cr.yaml"
kubectl apply --server-side -f "$TMP/cdi-operator.yaml"
kubectl apply --server-side -f "$TMP/cdi-cr.yaml"
kubectl apply -f k8s/kubevirt/cdi-cr.yaml
kubectl -n cdi wait cdi/cdi --for=condition=Available --timeout=900s
kubectl get nodes -o wide
kubectl get pods -n kubevirt
kubectl get pods -n cdi
kubectl -n kubevirt wait --for=condition=Ready pods --all --timeout=300s
kubectl -n cdi wait --for=condition=Ready pods --all --timeout=300s
echo "KubeVirt ${KUBEVIRT_VERSION} and CDI ${CDI_VERSION} are Available."
echo "Hardware virtualization is required; KubeVirt software emulation remains disabled."
