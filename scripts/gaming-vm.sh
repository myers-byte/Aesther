#!/usr/bin/env bash
set -euo pipefail
QEMU="${AETHER_QEMU:-qemu-system-x86_64}"
DISK="${AETHER_GAMING_DISK:-build/aether-gaming.qcow2}"
MEMORY="${AETHER_GAMING_MEMORY:-8192}"
CPUS="${AETHER_GAMING_CPUS:-4}"
ACCEL="${AETHER_ACCEL:-auto}"
GPU_MODE="${GPU:-none}"
command -v "$QEMU" >/dev/null || { echo "Missing $QEMU" >&2; exit 127; }
[[ -f "$DISK" ]] || { echo "Missing disk: $DISK (create it explicitly first)" >&2; exit 2; }
[[ "$MEMORY" =~ ^[0-9]+$ && "$CPUS" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid memory/CPU settings" >&2; exit 2; }
if [[ "$ACCEL" == auto ]]; then [[ -r /dev/kvm && -w /dev/kvm ]] && ACCEL=kvm || ACCEL=tcg; fi
[[ "$ACCEL" == kvm || "$ACCEL" == tcg ]] || { echo "AETHER_ACCEL must be auto, kvm or tcg" >&2; exit 2; }
if [[ "$GPU_MODE" == passthrough ]]; then
  [[ "$ACCEL" == kvm ]] || { echo "GPU passthrough requires KVM; TCG cannot provide VFIO passthrough" >&2; exit 2; }
  [[ -n "${AETHER_VFIO_PCI_IDS:-}" ]] || { echo "Set AETHER_VFIO_PCI_IDS to explicit, pre-bound PCI IDs (e.g. 0000:01:00.0)" >&2; exit 2; }
  [[ -c /dev/vfio/vfio ]] || { echo "VFIO control device missing" >&2; exit 2; }
fi
args=(-machine "q35,accel=$ACCEL" -cpu "$([[ "$ACCEL" == kvm ]] && echo host || echo max)"
      -m "$MEMORY" -smp "$CPUS" -drive "file=$DISK,if=virtio,format=qcow2"
      -nic user,model=virtio-net-pci -display "${AETHER_DISPLAY:-gtk}")
if [[ "$GPU_MODE" == passthrough ]]; then
  IFS=',' read -r -a ids <<< "$AETHER_VFIO_PCI_IDS"
  for id in "${ids[@]}"; do
    [[ "$id" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}[.][0-7]$ ]] || { echo "Invalid PCI BDF: $id" >&2; exit 2; }
    path="/sys/bus/pci/devices/$id"
    [[ -e "$path" && -L "$path/iommu_group" ]] || { echo "No IOMMU group for $id" >&2; exit 2; }
    group="$(basename "$(readlink -f "$path/iommu_group")")"
    [[ -c "/dev/vfio/$group" ]] || { echo "VFIO group $group is not available; bind devices manually after reviewing the entire group" >&2; exit 2; }
    for member in "/sys/kernel/iommu_groups/$group/devices/"*; do
      [[ -e "$member" ]] || { echo "Empty IOMMU group $group" >&2; exit 2; }
      driver="$(basename "$(readlink -f "$member/driver" 2>/dev/null || true)")"
      [[ "$driver" == vfio-pci ]] || { echo "IOMMU group $group is not wholly bound to vfio-pci; refusing unsafe assignment" >&2; exit 2; }
    done
    args+=(-device "vfio-pci,host=$id")
  done
else
  echo "GPU mode=$GPU_MODE; using emulated/virtio display. GPU acceleration is not implied."
fi
echo "Launching gaming VM: accelerator=$ACCEL gpu=$GPU_MODE"
exec "$QEMU" "${args[@]}"
