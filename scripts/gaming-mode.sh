#!/usr/bin/env bash
set -euo pipefail
GPU="${GPU:-auto}"
[[ "${1:-}" == --check ]] && exec bash "$(dirname "$0")/gpu-preflight.sh"
echo "Gaming profile: $GPU"
for t in gamescope gamemoderun mangohud vulkaninfo; do command -v "$t" || echo "Optional component missing: $t"; done
if [[ "$GPU" == passthrough ]]; then echo 'Run reviewed IOMMU preflight first; this script never detaches host devices.'; exit 4; fi
echo 'Gaming prerequisites inspected; launch games through installed launcher.'
