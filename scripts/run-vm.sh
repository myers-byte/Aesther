#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DISK="${AETHER_DISK:-$ROOT/build/aether-guest.qcow2}"; MEMORY="${AETHER_MEMORY:-2048}"; CPUS="${AETHER_CPUS:-2}"; ACCEL="${AETHER_ACCEL:-auto}"; QEMU="${AETHER_QEMU:-qemu-system-x86_64}"; QMP_SOCKET="${AETHER_QMP_SOCKET:-$ROOT/build/aether-qmp.sock}"
command -v "$QEMU" >/dev/null || { echo "Missing $QEMU" >&2; exit 2; }
[[ -f "$DISK" ]] || { echo 'Create disk first: make vm-disk' >&2; exit 2; }
[[ "$MEMORY" =~ ^[0-9]+$ && "$CPUS" =~ ^[0-9]+$ ]] || exit 2
case "$ACCEL" in auto) if [[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]]; then ACCEL=kvm; else ACCEL=tcg; fi;; kvm) [[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]] || { echo 'KVM not usable' >&2; exit 3; };; tcg) ;; *) echo 'ACCEL must be auto/kvm/tcg' >&2; exit 2;; esac
mkdir -p "$(dirname "$QMP_SOCKET")"
if [[ -e "$QMP_SOCKET" ]]; then
  echo "QMP socket path already exists: $QMP_SOCKET" >&2
  echo 'Check whether a VM is already running; remove a stale socket manually only after confirming it is stopped.' >&2
  exit 4
fi
echo "AETHER VM: $ACCEL; QMP socket: $QMP_SOCKET"
exec "$QEMU" -machine q35,accel="$ACCEL" -m "$MEMORY" -smp "$CPUS" -drive "file=$DISK,if=virtio,format=qcow2" -netdev user,id=n0 -device virtio-net-pci,netdev=n0 -display none -serial mon:stdio -qmp "unix:$QMP_SOCKET,server=on,wait=off" -no-reboot
