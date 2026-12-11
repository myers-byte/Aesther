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
kubectl get nodes -l kubevirt.io/schedulable=true --no-headers | grep -q . || { echo "No KVM-schedulable nodes" >&2; exit 1; }
echo "== KubeVirt and CDI pod readiness =="
kubectl -n kubevirt wait --for=condition=Ready pods --all --timeout=30s
kubectl -n cdi wait --for=condition=Ready pods --all --timeout=30s
echo "== AETHER guest storage imports =="
kubectl -n aether-vms wait dv/aetheros-live-iso --for=jsonpath='{.status.phase}'=Succeeded --timeout=10s
kubectl -n aether-vms wait dv/aetheros-persistence --for=jsonpath='{.status.phase}'=Succeeded --timeout=10s
kubectl -n aether-vms wait pvc/aetheros-live-iso pvc/aetheros-persistence --for=jsonpath='{.status.phase}'=Bound --timeout=10s
echo "== AETHER guest =="
kubectl -n aether-vms get vm,vmi,dv,pvc -o wide
echo "== Guest readiness =="
kubectl -n aether-vms wait vmi/aetheros-desktop --for=condition=Ready --timeout=10s
echo "== KubeVirt API adapter acceptance via Control Center =="
kubectl -n aether-system rollout status deployment/control-center --timeout=30s
STATUS_JSON="$(kubectl -n aether-system exec deployment/control-center -- python -c 'import json; from aether.kubevirt import KubeVirtClient; print(json.dumps(KubeVirtClient().status()))')"
python3 - "$STATUS_JSON" <<'PY'
import json, sys
status = json.loads(sys.argv[1])
if not status.get("configured") or not status.get("available"):
    raise SystemExit("Control Center KubeVirt API adapter unavailable: " + str(status.get("reason")))
if not status.get("ready"):
    raise SystemExit("Control Center does not observe a Ready guest VMI")
if any(item.get("phase") != "Succeeded" for item in status.get("data_volumes", [])):
    raise SystemExit("Control Center does not observe both CDI DataVolumes as Succeeded")
print(json.dumps(status, sort_keys=True))
PY
echo "== VM graphical console command =="
echo "virtctl vnc aetheros-desktop -n aether-vms"
