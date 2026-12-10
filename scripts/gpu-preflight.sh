#!/usr/bin/env bash
set -euo pipefail
echo '[GPU] PCI inventory'; command -v lspci >/dev/null && lspci -nnk | grep -A3 -Ei 'VGA|3D|Display' || true
for p in /dev/dri/renderD* /dev/nvidia*; do [[ -e "$p" ]] && ls -l "$p"; done
[[ -d /sys/kernel/iommu_groups ]] && find /sys/kernel/iommu_groups -mindepth 1 -maxdepth 1 -type d | wc -l | xargs echo 'IOMMU groups:' || echo 'IOMMU unavailable'
[[ -d /dev/vfio ]] && ls -la /dev/vfio || echo 'VFIO unavailable'
command -v vulkaninfo >/dev/null && vulkaninfo --summary || echo 'Vulkan unverified'
