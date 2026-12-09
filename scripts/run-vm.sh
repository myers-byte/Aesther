#!/usr/bin/env bash
set -euo pipefail
DISK="${AETHER_DISK:-build/aether-guest.qcow2}"; MEMORY="${AETHER_MEMORY:-2048}"; CPUS="${AETHER_CPUS:-2}"; ACCEL="${AETHER_ACCEL:-auto}"; QEMU="${AETHER_QEMU:-qemu-system-x86_64}"
command -v "$QEMU" >/dev/null || { echo "Missing $QEMU" >&2; exit 127; }
[[ -f "$DISK" ]] || { echo "Create disk first: make vm-disk" >&2; exit 2; }
[[ "$MEMORY" =~ ^[0-9]+$ && "$CPUS" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid memory/CPU values" >&2; exit 2; }
if [[ "$ACCEL" == auto ]]; then [[ -r /dev/kvm && -w /dev/kvm ]] && ACCEL=kvm || ACCEL=tcg; fi
[[ "$ACCEL" == tcg || "$ACCEL" == kvm ]] || { echo "ACCEL must be auto, kvm or tcg" >&2; exit 2; }
[[ "$ACCEL" != kvm || ( -r /dev/kvm && -w /dev/kvm ) ]] || { echo "KVM requested but inaccessible" >&2; exit 2; }
echo "QEMU accelerator=$ACCEL"; exec "$QEMU" -machine "q35,accel=$ACCEL" -m "$MEMORY" -smp "$CPUS" -drive "file=$DISK,if=virtio,format=qcow2" -nic user,model=virtio-net-pci -display none -serial mon:stdio
