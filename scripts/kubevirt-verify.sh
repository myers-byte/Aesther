#!/usr/bin/env bash
set -Eeuo pipefail
command -v kubectl >/dev/null 2>&1 || { echo "kubectl is required" >&2; exit 1; }
command -v virtctl >/dev/null 2>&1 || { echo "virtctl is required" >&2; exit 1; }
echo "== KubeVirt operator =="
kubectl -n kubevirt get kv kubevirt -o jsonpath='{.status.phase} {.status.conditions[?(@.type=="Available")].status}{"\n"}'
echo "== CDI operator =="
kubectl -n cdi get cdi cdi -o jsonpath='{.status.phase} {.status.conditions[?(@.type=="Available")].status}{"\n"}'
echo "== KVM-capable schedulable nodes =="
kubectl get nodes -l kubevirt.io/schedulable=true -o wide
echo "== AETHER guest storage imports =="
kubectl -n aether-vms wait dv/aetheros-live-iso --for=jsonpath='{.status.phase}'=Succeeded --timeout=10s
kubectl -n aether-vms wait dv/aetheros-persistence --for=jsonpath='{.status.phase}'=Succeeded --timeout=10s
echo "== AETHER guest =="
kubectl -n aether-vms get vm,vmi,dv,pvc -o wide
echo "== Guest readiness =="
kubectl -n aether-vms wait vmi/aetheros-desktop --for=condition=Ready --timeout=10s
echo "== VM graphical console command =="
echo "virtctl vnc aetheros-desktop -n aether-vms"
