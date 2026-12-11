#!/usr/bin/env bash
set -Eeuo pipefail
KUBEVIRT_VERSION="${KUBEVIRT_VERSION:-v1.10.0}"
CDI_VERSION="${CDI_VERSION:-v1.67.0}"
fail() { echo "kubevirt-install: $*" >&2; exit 1; }
command -v kubectl >/dev/null 2>&1 || fail "kubectl is required"
command -v k3s >/dev/null 2>&1 || fail "this supported profile requires a self-hosted K3s cluster"
command -v python3 >/dev/null 2>&1 || fail "python3 is required for Kubernetes version checks"
[[ "$(uname -m)" == "x86_64" ]] || fail "AetherOS guest profile currently requires an x86_64 KVM host"
[[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]] || fail "/dev/kvm is not accessible; refusing to enable emulation as a production substitute"
grep -Eq '(^| )(vmx|svm)( |$)' /proc/cpuinfo || fail "CPU virtualization extension (vmx/svm) is not exposed to this host"
if command -v modprobe >/dev/null 2>&1; then
  modprobe kvm || fail "cannot load KVM"
  modprobe kvm_intel 2>/dev/null || modprobe kvm_amd 2>/dev/null || true
fi
K8S_VERSION="$(kubectl version -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["serverVersion"]["gitVersion"])')"
python3 - "$K8S_VERSION" <<'PY'
import re, sys
match = re.match(r"^v1\.(\d+)\.", sys.argv[1])
if not match or not 35 <= int(match.group(1)) <= 37:
    raise SystemExit("KubeVirt v1.10.0 supports Kubernetes 1.35–1.37; detected " + sys.argv[1])
PY
kubectl get nodes -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); bad=[n["metadata"]["name"] for n in d["items"] if not any(c["type"]=="Ready" and c["status"]=="True" for c in n.get("status",{}).get("conditions",[]))]; arch=[n["metadata"]["name"] for n in d["items"] if n.get("status",{}).get("nodeInfo",{}).get("architecture")!="amd64"]; sys.exit("K3s nodes not Ready: "+",".join(bad) if bad else ("AetherOS KubeVirt profile requires amd64 nodes: "+",".join(arch) if arch else 0))'
kubectl create namespace kubevirt --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --server-side -f "https://github.com/kubevirt/kubevirt/releases/download/${KUBEVIRT_VERSION}/kubevirt-operator.yaml"
kubectl apply --server-side -f "https://github.com/kubevirt/kubevirt/releases/download/${KUBEVIRT_VERSION}/kubevirt-cr.yaml"
kubectl apply -f k8s/kubevirt/kubevirt-cr.yaml
kubectl -n kubevirt wait kv/kubevirt --for=condition=Available --timeout=900s
kubectl create namespace cdi --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --server-side -f "https://github.com/kubevirt/containerized-data-importer/releases/download/${CDI_VERSION}/cdi-operator.yaml"
kubectl apply --server-side -f "https://github.com/kubevirt/containerized-data-importer/releases/download/${CDI_VERSION}/cdi-cr.yaml"
kubectl apply -f k8s/kubevirt/cdi-cr.yaml
kubectl -n cdi wait cdi/cdi --for=condition=Available --timeout=900s
kubectl get nodes -o wide
kubectl get pods -n kubevirt
kubectl get pods -n cdi
echo "KubeVirt ${KUBEVIRT_VERSION} and CDI ${CDI_VERSION} are Available."
echo "Hardware virtualization is required; KubeVirt software emulation remains disabled."
