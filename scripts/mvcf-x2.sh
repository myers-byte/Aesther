#!/usr/bin/env sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
if [ -z "${AETHER_OPERATOR_TOKEN:-}" ]; then
  echo "Set AETHER_OPERATOR_TOKEN to the existing AETHER operator token." >&2
  exit 2
fi
exec python3 -m mvcf_x2.service
