#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DISK="${AETHER_DISK:-$ROOT/build/aether-guest.qcow2}"; MEMORY="${AETHER_MEMORY:-2048}"; CPUS="${AETHER_CPUS:-2}"; ACCEL="${AETHER_ACCEL:-auto}"; QEMU="${AETHER_QEMU:-qemu-system-x86_64}"
command -v "$QEMU" >/dev/null || { echo "Missing $QEMU" >&2; exit 2; }
[[ -f "$DISK" ]] || { echo 'Create disk first: make vm-disk' >&2; exit 2; }
[[ "$MEMORY" =~ ^[0-9]+$ && "$CPUS" =~ ^[0-9]+$ ]] || exit 2
case "$ACCEL" in auto) if [[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]]; then ACCEL=kvm; else ACCEL=tcg; fi;; kvm) [[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]] || { echo 'KVM not usable' >&2; exit 3; };; tcg);; *) echo 'ACCEL must be auto/kvm/tcg' >&2; exit 2;; esac
echo "AETHER VM: $ACCEL"
exec "$QEMU" -machine q35,accel="$ACCEL" -m "$MEMORY" -smp "$CPUS" -drive "file=$DISK,if=virtio,format=qcow2" -netdev user,id=n0 -device virtio-net-pci,netdev=n0 -display none -serial mon:stdio -no-reboot
