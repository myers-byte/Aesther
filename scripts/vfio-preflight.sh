#!/usr/bin/env bash
set -euo pipefail
BDF="${1:-}"
[[ "$BDF" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]$ ]] || { echo 'Usage: vfio-preflight.sh PCI_BDF' >&2; exit 2; }
DEV="/sys/bus/pci/devices/$BDF"; [[ -d "$DEV" ]] || { echo 'PCI device not found' >&2; exit 2; }
[[ -L "$DEV/iommu_group" ]] || { echo 'No IOMMU group; passthrough unavailable' >&2; exit 3; }
G="$(basename "$(readlink "$DEV/iommu_group")")"; echo "Device $BDF IOMMU group $G"
for d in "/sys/kernel/iommu_groups/$G/devices/"*; do echo "group member $(basename "$d")"; done
echo 'Read-only preflight: no driver unbinding or device changes.'
