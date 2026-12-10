#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export AETHER_QMP_SOCKET="${AETHER_QMP_SOCKET:-$ROOT/build/aether-qmp.sock}"
exec python3 "$ROOT/scripts/vm-control.py" "$@"
