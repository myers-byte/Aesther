#!/usr/bin/env bash
set -euo pipefail
MODE="${1:---print}"
ARCH="$(uname -m)"
case "$ARCH" in x86_64) ;; *) echo "This template is x86_64-specific; derive CPU isolation for $ARCH manually." >&2; exit 3;; esac
CPUS="$(getconf _NPROCESSORS_ONLN)"
if (( CPUS < 4 )); then echo "At least four logical CPUs recommended; found $CPUS" >&2; exit 3; fi
echo "Detected $CPUS logical CPUs. Candidate isolation: isolcpus=2-$((CPUS-1)) nohz_full=2-$((CPUS-1)) rcu_nocbs=2-$((CPUS-1)) irqaffinity=0-1"
echo "No bootloader or kernel parameters are modified."
[[ "$MODE" == --print ]] || { echo "Only --print is supported. Apply boot changes manually after review." >&2; exit 2; }
