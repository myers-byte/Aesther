#!/usr/bin/env bash
set -euo pipefail
echo 'AETHER agent plane: allowlisted task interface only; no arbitrary shell execution.'
PYTHONPATH="$(cd "$(dirname "$0")/.." && pwd)/src" python3 - <<'PY'
from aether.jobs import ALLOWED
print("Allowed job kinds:", ", ".join(sorted(ALLOWED)))
PY
