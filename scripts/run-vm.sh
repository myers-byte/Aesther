#!/usr/bin/env bash
set -euo pipefail
DISK="${AETHER_DISK:-build/aether-guest.qcow2}"; MEMORY="${AETHER_MEMORY:-2048}"; CPUS="${AETHER_CPUS:-2}"; ACCEL="${AETHER_ACCEL:-tcg}"
[[ -f "$DISK" ]] || { echo "Create disk first: make vm-disk" >&2; exit 2; }
[[ "$ACCEL" == tcg || "$ACCEL" == kvm ]] || { echo 'Invalid accelerator' >&2; exit 2; }
if [[ "$ACCEL" == kvm && ! -r /dev/kvm ]]; then echo 'KVM unavailable; use TCG' >&2; exit 2; fi
exec qemu-system-x86_64 -machine q35 -accel "$ACCEL" -m "$MEMORY" -smp "$CPUS" -drive "file=$DISK,if=virtio,format=qcow2" -nic user,model=virtio-net-pci -display none -serial mon:stdio
