#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
echo 'AETHER agent executor: fixed read-only task allowlist; no arbitrary shell.'
python3 - <<'PY'
from aether.jobs import ALLOWED
print("Allowed job kinds:", ", ".join(sorted(ALLOWED)))
PY
echo 'Start the local queue worker with: make workers'
