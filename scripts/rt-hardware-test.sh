#!/usr/bin/env bash
set -euo pipefail
OUT="${AETHER_RT_OUTPUT:-build/rt-cyclictest.txt}"
DURATION_LOOPS="${AETHER_RT_LOOPS:-30000}"
PRIORITY="${AETHER_RT_PRIORITY:-95}"
INTERVAL_US="${AETHER_RT_INTERVAL_US:-1000}"
[[ "$DURATION_LOOPS" =~ ^[1-9][0-9]*$ && "$PRIORITY" =~ ^[1-9][0-9]?$ && "$INTERVAL_US" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid cyclictest parameters" >&2; exit 2; }
command -v cyclictest >/dev/null || { echo "Install rt-tests (cyclictest)" >&2; exit 127; }
rt=0
if [[ -r /sys/kernel/realtime ]] && [[ "$(cat /sys/kernel/realtime)" == "1" ]]; then rt=1; fi
config="/boot/config-$(uname -r)"
if [[ -r "$config" ]] && grep -qx 'CONFIG_PREEMPT_RT=y' "$config"; then rt=1; fi
if [[ -r /proc/config.gz ]] && zcat /proc/config.gz 2>/dev/null | grep -qx 'CONFIG_PREEMPT_RT=y'; then rt=1; fi
[[ "$rt" == 1 ]] || { echo "Booted kernel does not report CONFIG_PREEMPT_RT; refusing to label this an RT test" >&2; exit 3; }
mkdir -p "$(dirname "$OUT")"
echo "kernel=$(uname -r) loops=$DURATION_LOOPS priority=$PRIORITY interval_us=$INTERVAL_US" | tee "$OUT"
cyclictest --mlockall --priority="$PRIORITY" --interval="$INTERVAL_US" --loops="$DURATION_LOOPS" --quiet 2>&1 | tee -a "$OUT"
echo "RT test completed. Compare observed maximum latency with the target-specific deadline budget."
