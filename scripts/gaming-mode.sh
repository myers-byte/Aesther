#!/usr/bin/env bash
set -euo pipefail
GPU_MODE="${GPU:-auto}"; echo "AETHER gaming profile: $GPU_MODE"
if [[ "$GPU_MODE" == passthrough ]]; then
 [[ -r /dev/kvm && -w /dev/kvm ]] || { echo "KVM required" >&2; exit 2; }
 [[ -d /dev/vfio ]] || { echo "VFIO unavailable" >&2; exit 2; }
 echo "VFIO preflight only: configure IOMMU groups and explicit PCI IDs; no devices detached."; exit 0
fi
for c in gamescope mangohud gamemoderun vulkaninfo; do command -v "$c" >/dev/null 2>&1 && echo "available: $c" || echo "optional missing: $c"; done
if command -v gamemoderun >/dev/null 2>&1 && [[ $# -gt 0 ]]; then exec gamemoderun "$@"; fi
[[ $# -eq 0 ]] || exec "$@"
echo "Install Steam/Proton/Wine separately; proprietary binaries are not bundled."
