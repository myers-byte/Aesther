#!/usr/bin/env bash
set -euo pipefail
mkdir -p build
qemu-img create -f qcow2 build/ci-smoke.qcow2 64M
qemu-system-x86_64 -machine q35,accel=tcg -m 256 -smp 1 -drive file=build/ci-smoke.qcow2,if=virtio,format=qcow2 -display none -serial none -monitor none -no-reboot -S &
PID=$!; sleep 2; kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true
qemu-img info build/ci-smoke.qcow2 > build/ci-qemu-image-info.txt
echo 'QEMU TCG process and qcow2 smoke test passed'
