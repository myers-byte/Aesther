#!/usr/bin/env bash
set -Eeuo pipefail
command -v kubectl >/dev/null 2>&1 || { echo "kubectl is required" >&2; exit 1; }
command -v virtctl >/dev/null 2>&1 || { echo "virtctl is required" >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "curl is required" >&2; exit 1; }
command -v base64 >/dev/null 2>&1 || { echo "base64 is required" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 1; }
TMP="$(mktemp -d)"
PF_PID=""
cleanup() { if [[ -n "$PF_PID" ]]; then kill "$PF_PID" 2>/dev/null || true; wait "$PF_PID" 2>/dev/null || true; fi; rm -rf "$TMP"; }
trap cleanup EXIT
PORT="${AETHER_VERIFY_PORT:-18787}"
[[ "$PORT" =~ ^[0-9]{4,5}$ ]] && ((PORT >= 1024 && PORT <= 65535)) || { echo "AETHER_VERIFY_PORT must be 1024..65535" >&2; exit 1; }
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
echo "== Control Center HTTPS and operator authentication =="
kubectl -n aether-system get secret aether-control-tls -o go-template='{{index .data "ca.crt"}}' | base64 -d > "$TMP/control-ca.crt"
kubectl -n aether-system get secret aether-operator -o go-template='{{index .data "token"}}' | base64 -d > "$TMP/operator-token"
printf 'header = "Authorization: Bearer %s"\\n' "$(cat "$TMP/operator-token")" > "$TMP/curl.conf"
kubectl -n aether-system port-forward service/control-center "${PORT}:8787" >"$TMP/control-port-forward.log" 2>&1 &
PF_PID=$!
ready=0
for _ in $(seq 1 30); do
  if (echo >/dev/tcp/127.0.0.1/"$PORT") >/dev/null 2>&1; then ready=1; break; fi
  kill -0 "$PF_PID" 2>/dev/null || { cat "$TMP/control-port-forward.log" >&2; echo "Control Center port-forward exited" >&2; exit 1; }
  sleep 1
done
[[ "$ready" == 1 ]] || { echo "Control Center HTTPS port-forward did not become reachable" >&2; exit 1; }
curl --silent --show-error --fail --config "$TMP/curl.conf" --cacert "$TMP/control-ca.crt" "https://localhost:$PORT/api/health" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("ok") is True and d.get("service") == "aether-control"'
kill "$PF_PID" 2>/dev/null || true
wait "$PF_PID" 2>/dev/null || true
PF_PID=""
echo "== NATS authenticated TLS connectivity from Control Center =="
kubectl -n aether-system exec -i deployment/control-center -- python - <<'PY'
import asyncio
from aether.nats_bus import JetStreamBus
async def main():
    client = await JetStreamBus()._connect()
    await client.close()
asyncio.run(main())
PY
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
