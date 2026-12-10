#!/usr/bin/env bash
set -euo pipefail
INTERVAL="${AETHER_META_INTERVAL:-10}"; [[ "$INTERVAL" =~ ^[1-9][0-9]{0,3}$ ]] || exit 2
echo "AETHER observe→aggregate→analyse→assess→inspect→evaluate→propose→verify"
while :; do date -Is; uptime; free -b | head -n 2; command -v vmstat >/dev/null && vmstat 1 2 | tail -n 1 || true; echo "Observation only: no autonomous privileged tuning."; sleep "$INTERVAL"; done
