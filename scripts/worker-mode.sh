#!/usr/bin/env bash
set -euo pipefail
echo "CPU worker profile selected; GPU=${GPU:-none}"
if [[ "${GPU:-none}" != none && "${GPU:-none}" != cpu ]]; then bash "$(dirname "$0")/gpu-preflight.sh"; fi
