#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILDROOT="$ROOT/build/buildroot"
EXTERNAL="$ROOT/os/buildroot-external"
RT_FRAGMENT="$EXTERNAL/kernel/aether-rt.fragment"
BUILDROOT_VERSION="2025.02.1"

fail() {
  echo "AetherOS build gate: $*" >&2
  exit 1
}

[[ -s "$RT_FRAGMENT" ]] || fail "missing PREEMPT_RT fragment: $RT_FRAGMENT"
grep -qx 'CONFIG_PREEMPT_RT=y' "$RT_FRAGMENT" || fail "PREEMPT_RT must be selected in $RT_FRAGMENT"
grep -qx 'CONFIG_EXPERT=y' "$EXTERNAL/board/aether/linux.config" || fail "CONFIG_EXPERT=y is required for the Linux 6.12 PREEMPT_RT option"

mkdir -p "$ROOT/build"
if [[ -e "$BUILDROOT" && ! -d "$BUILDROOT/.git" ]]; then
  fail "existing buildroot directory is not a Git checkout; move it aside manually; refusing to delete existing data"
fi
if [[ ! -d "$BUILDROOT/.git" ]]; then
  git clone --depth 1 --branch "$BUILDROOT_VERSION" https://github.com/buildroot/buildroot.git "$BUILDROOT"
else
  actual_version="$(git -C "$BUILDROOT" describe --tags --exact-match 2>/dev/null || true)"
  [[ "$actual_version" == "$BUILDROOT_VERSION" ]] || fail "existing Buildroot checkout is not pinned to $BUILDROOT_VERSION (found: ${actual_version:-unknown}); remove build/buildroot and retry"
fi

JOBS="${AETHER_BUILD_JOBS:-$(nproc)}"
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || fail "AETHER_BUILD_JOBS must be a positive integer"
make -C "$BUILDROOT" -j"$JOBS" BR2_EXTERNAL="$EXTERNAL" aether_x86_64_defconfig
make -C "$BUILDROOT" -j"$JOBS" BR2_EXTERNAL="$EXTERNAL"

IMAGE_DIR="$BUILDROOT/output/images"
mapfile -t kernel_configs < <(find "$BUILDROOT/output/build" -mindepth 2 -maxdepth 2 -type f -path '*/linux-*/.config' -print)
[[ "${#kernel_configs[@]}" -eq 1 ]] || fail "expected exactly one configured Linux kernel, found ${#kernel_configs[@]}"
KERNEL_CONFIG="${kernel_configs[0]}"

grep -qx 'CONFIG_EXPERT=y' "$KERNEL_CONFIG" || fail "final kernel .config does not contain CONFIG_EXPERT=y"
grep -qx 'CONFIG_PREEMPT_RT=y' "$KERNEL_CONFIG" || {
  echo "Final kernel configuration did not enable PREEMPT_RT: $KERNEL_CONFIG" >&2
  grep -E '^(CONFIG_EXPERT|CONFIG_PREEMPT|CONFIG_PREEMPT_RT)=|^# CONFIG_PREEMPT_RT' "$KERNEL_CONFIG" >&2 || true
  fail "PREEMPT_RT was requested but not selected by Kconfig"
}

# These drivers must be built into the kernel (not modules): the root
# filesystem is mounted directly from QEMU's virtio block device before
# userspace or an initramfs can load modules.
for required_option in CONFIG_VIRTIO=y CONFIG_VIRTIO_PCI=y CONFIG_VIRTIO_BLK=y CONFIG_EXT4_FS=y CONFIG_SERIAL_8250=y CONFIG_SERIAL_8250_CONSOLE=y; do
  if ! grep -qx "$required_option" "$KERNEL_CONFIG"; then
    echo "Missing required built-in boot option: $required_option" >&2
    grep -E '^(CONFIG_VIRTIO|CONFIG_VIRTIO_PCI|CONFIG_VIRTIO_BLK|CONFIG_EXT4_FS|CONFIG_SERIAL_8250|CONFIG_SERIAL_8250_CONSOLE)=|^# (CONFIG_VIRTIO|CONFIG_VIRTIO_PCI|CONFIG_VIRTIO_BLK|CONFIG_EXT4_FS|CONFIG_SERIAL_8250|CONFIG_SERIAL_8250_CONSOLE) is not set' "$KERNEL_CONFIG" >&2 || true
    fail "final kernel config cannot guarantee virtio rootfs and serial boot"
  fi
done

for image in bzImage rootfs.ext4; do
  [[ -s "$IMAGE_DIR/$image" ]] || fail "required image artifact is missing: $IMAGE_DIR/$image"
done

(
  cd "$IMAGE_DIR"
  sha256sum bzImage rootfs.ext4 > SHA256SUMS
  sha256sum -c SHA256SUMS
)

echo "PASS: AetherOS Buildroot kernel and rootfs artifacts verified."
echo "Kernel config: $KERNEL_CONFIG"
echo "Image directory: $IMAGE_DIR"
echo "NOTE: PREEMPT_RT config acceptance is not a hard-real-time latency certification."
