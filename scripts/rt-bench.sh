#!/usr/bin/env bash
set -euo pipefail
OUT="${1:-build/rt-cyclictest.txt}"
mkdir -p "$(dirname "$OUT")"
command -v cyclictest >/dev/null || { echo "cyclictest not installed (rt-tests)." >&2; exit 2; }
[[ -e /sys/kernel/realtime ]] || echo "WARNING: running kernel may not be PREEMPT_RT." >&2
sudo cyclictest -m -Sp90 -i1000 -D60s -q | tee "$OUT"
echo "Saved $OUT"
