#!/usr/bin/env bash
set -euo pipefail
DISK="${AETHER_DISK:-build/aether-guest.qcow2}"
MEMORY="${AETHER_MEMORY:-2048}"
CPUS="${AETHER_CPUS:-2}"
REQUESTED="${AETHER_ACCEL:-auto}"
[[ -f "$DISK" ]] || { echo "Create disk first: make vm-disk" >&2; exit 2; }
command -v qemu-system-x86_64 >/dev/null 2>&1 || { echo "qemu-system-x86_64 is not installed" >&2; exit 2; }
case "$REQUESTED" in
  auto) if [[ -r /dev/kvm && -w /dev/kvm ]]; then ACCEL=kvm; else ACCEL=tcg; fi ;;
  kvm) [[ -r /dev/kvm && -w /dev/kvm ]] || { echo "KVM unavailable; choose ACCEL=tcg" >&2; exit 2; }; ACCEL=kvm ;;
  tcg) ACCEL=tcg ;;
  *) echo "AETHER_ACCEL must be auto, kvm or tcg" >&2; exit 2 ;;
esac
QEMU_ARGS=(-name aether-cli -machine q35 -accel "$ACCEL" -m "$MEMORY" -smp "$CPUS"
  -drive "file=$DISK,if=virtio,format=qcow2" -nic user,model=virtio-net-pci
  -display none -serial mon:stdio -no-reboot)
if [[ -n "${AETHER_CLOUD_INIT_DIR:-}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  SEED_ISO="${AETHER_CLOUD_INIT_OUTPUT:-$PWD/build/cloud-init/seed.iso}"
  PYTHONPATH="$SCRIPT_DIR/../src" python3 -m aether.seedimage "$AETHER_CLOUD_INIT_DIR" "$SEED_ISO"
  QEMU_ARGS+=(-drive "file=$SEED_ISO,format=raw,if=virtio,readonly=on")
fi
exec qemu-system-x86_64 "${QEMU_ARGS[@]}"
