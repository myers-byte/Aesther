#!/usr/bin/env bash
set -euo pipefail
ARCH="${AETHER_ARCH:-$(uname -m)}"
DISK="${AETHER_DISK:-build/aether-guest.qcow2}"
MEMORY="${AETHER_MEMORY:-2048}"
CPUS="${AETHER_CPUS:-2}"
ACCEL="${AETHER_ACCEL:-auto}"
case "$ARCH" in
  x86_64|amd64) QEMU="${AETHER_QEMU:-qemu-system-x86_64}"; MACHINE=q35; TCG_CPU=max ;;
  aarch64|arm64) QEMU="${AETHER_QEMU:-qemu-system-aarch64}"; MACHINE=virt; TCG_CPU=max ;;
  riscv64) QEMU="${AETHER_QEMU:-qemu-system-riscv64}"; MACHINE=virt; TCG_CPU=rv64 ;;
  *) echo "Unsupported AETHER_ARCH=$ARCH (supported: x86_64, aarch64, riscv64)" >&2; exit 2 ;;
esac
command -v "$QEMU" >/dev/null || { echo "Missing $QEMU" >&2; exit 127; }
[[ -f "$DISK" ]] || { echo "Create or install a bootable disk first: $DISK" >&2; exit 2; }
[[ "$MEMORY" =~ ^[0-9]+$ && "$CPUS" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid memory/CPU settings" >&2; exit 2; }
if [[ "$ACCEL" == auto ]]; then
  if [[ "$ARCH" == x86_64 || "$ARCH" == amd64 ]] && [[ -r /dev/kvm && -w /dev/kvm ]]; then ACCEL=kvm; else ACCEL=tcg; fi
fi
[[ "$ACCEL" == kvm || "$ACCEL" == tcg ]] || { echo "AETHER_ACCEL must be auto, kvm or tcg" >&2; exit 2; }
if [[ "$ACCEL" == kvm ]]; then
  [[ -r /dev/kvm && -w /dev/kvm ]] || { echo "KVM requested but /dev/kvm is inaccessible" >&2; exit 2; }
  CPU=host
else CPU="$TCG_CPU"; fi
echo "AETHER multi-arch VM: arch=$ARCH qemu=$QEMU machine=$MACHINE accelerator=$ACCEL"
exec "$QEMU" -machine "$MACHINE,accel=$ACCEL" -cpu "$CPU" -m "$MEMORY" -smp "$CPUS" \
  -drive "file=$DISK,if=virtio,format=qcow2" -nic user -display none -serial mon:stdio
