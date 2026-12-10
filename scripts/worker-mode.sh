#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export AETHER_JOB_DB="${AETHER_JOB_DB:-$ROOT/var/jobs.sqlite3}"
exec python3 -m aether.worker "${@}"
