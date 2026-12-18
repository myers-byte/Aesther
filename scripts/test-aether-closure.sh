#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== Python syntax =="
python3 -m compileall -q src tests scripts

echo "== Shell syntax =="
bash -n scripts/*.sh os/build-os.sh os/debian-live/build.sh

echo "== Targeted boot/image regressions =="
python3 -m pytest -q tests/test_boot_test_buildroot.py tests/test_boot_test_iso.py tests/test_debian_live_build.py tests/test_boot_test_buildroot_arm64.py

echo "== Kernel gate source invariants =="
grep -Eq '^CONFIG_KVM=(m|y)$' scripts/build-tcg-test-kernel.sh || {
  echo "KVM production configuration check is malformed" >&2
  exit 1
}
grep -Fq 'AETHER_QEMU_GUEST_TEST=1' os/buildroot-external/board/aether/rootfs-overlay/usr/bin/aether-control
grep -Fq 'AETHER_QEMU_GUEST_TEST=1' os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/aether-control.service
if grep -Eq 'AETHER_ALLOW_REMOTE_BIND=1' os/buildroot-external/board/aether/rootfs-overlay/usr/bin/aether-control os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/aether-control.service; then
  echo "QEMU-only service must not enable general remote-bind mode" >&2
  exit 1
fi

echo "PASS: AetherOS closure static and targeted regression checks."
