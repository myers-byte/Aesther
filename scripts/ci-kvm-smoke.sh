#!/usr/bin/env bash
set -euo pipefail
command -v qemu-system-x86_64 >/dev/null
[[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]] || { echo 'KVM device not accessible' >&2; exit 3; }
qemu-system-x86_64 -machine q35,accel=kvm -m 128 -smp 1 -nodefaults -display none -serial none -monitor none -S &
PID=$!
cleanup(){ kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true; }
trap cleanup EXIT
sleep 2
kill -0 "$PID"
echo 'QEMU KVM process smoke passed (not a guest OS boot test).'
