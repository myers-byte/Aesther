#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; mkdir -p "$ROOT/build"; OUT="$ROOT/build/bench-$(date -u +%Y%m%dT%H%M%SZ).txt"
{ date -u; uname -a; nproc; command -v stress-ng >/dev/null && stress-ng --cpu 2 --timeout 10s --metrics-brief || echo 'SKIP stress-ng'; command -v fio >/dev/null && fio --name=aether --filename="$ROOT/build/bench.tmp" --size=32m --rw=write --bs=1m --runtime=5 --time_based --group_reporting || echo 'SKIP fio'; rm -f "$ROOT/build/bench.tmp"; command -v cyclictest >/dev/null && cyclictest -t1 -p80 -i1000 -D10s || echo 'SKIP cyclictest'; } 2>&1 | tee "$OUT"
