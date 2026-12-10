#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; OUT="$ROOT/build/meta"; mkdir -p "$OUT"
while :; do
 TS="$(date -u +%Y%m%dT%H%M%SZ)"
 { echo "time=$TS"; echo "kernel=$(uname -r)"; echo "load=$(cut -d' ' -f1-3 /proc/loadavg)"; awk '/MemAvailable/ {print}' /proc/meminfo; [[ -r /dev/kvm && -w /dev/kvm ]] && echo kvm=available || echo kvm=unavailable; [[ -r /sys/kernel/btf/vmlinux ]] && echo btf=available || echo btf=unavailable; } > "$OUT/observation-$TS.txt"
 echo "Recorded observation $TS"; [[ "${1:-}" == --once ]] && break; sleep "${AETHER_META_INTERVAL:-10}"
done
