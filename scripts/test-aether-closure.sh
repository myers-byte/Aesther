#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== Python syntax =="
python3 -m compileall -q src tests scripts

echo "== Shell syntax =="
bash -n scripts/*.sh os/build-os.sh os/debian-live/build.sh

echo "== Targeted boot/image regressions =="
python3 -m pytest -q tests/test_boot_test_buildroot.py tests/test_boot_test_iso.py tests/test_debian_live_build.py tests/test_boot_test_buildroot_arm64.py tests/test_security.py tests/test_ostree_transaction.py

echo "== Kernel gate source invariants =="
grep -Fq 'CONFIG_KVM=(m|y)' scripts/build-tcg-test-kernel.sh || {
  echo "KVM production configuration check is malformed" >&2
  exit 1
}
grep -Fq 'AETHER_API_HOST=127.0.0.1' os/buildroot-external/board/aether/rootfs-overlay/usr/bin/aether-control
grep -Fq 'Environment=AETHER_API_HOST=127.0.0.1' os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/aether-control.service
if grep -Eq 'AETHER_QEMU_GUEST_TEST|AETHER_API_HOST=0\.0\.0\.0' os/buildroot-external/board/aether/rootfs-overlay/usr/bin/aether-control os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/aether-control.service; then
  echo "Production AetherOS service must not enable QEMU test mode or wildcard API binding" >&2
  exit 1
fi

echo "PASS: AetherOS closure static and targeted regression checks."
