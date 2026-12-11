#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILDROOT="$ROOT/build/buildroot"
EXTERNAL="$ROOT/os/buildroot-external"
RT_FRAGMENT="$EXTERNAL/kernel/aether-rt.fragment"
if [[ ! -s "$RT_FRAGMENT" ]]; then
  echo "Required PREEMPT_RT kernel fragment is missing: $RT_FRAGMENT" >&2
  exit 3
fi
grep -q '^CONFIG_PREEMPT_RT=y$' "$RT_FRAGMENT" || {
  echo "PREEMPT_RT must be explicitly enabled in $RT_FRAGMENT" >&2
  exit 3
}
mkdir -p "$ROOT/build"
if [[ ! -d "$BUILDROOT" ]]; then
  git clone --depth 1 --branch 2025.02.1 https://github.com/buildroot/buildroot.git "$BUILDROOT"
fi
make -C "$BUILDROOT" BR2_EXTERNAL="$EXTERNAL" aether_x86_64_defconfig
make -C "$BUILDROOT" BR2_EXTERNAL="$EXTERNAL"
KERNEL_CONFIG="$BUILDROOT/output/build/linux-6.12.20/.config"
IMAGE_DIR="$BUILDROOT/output/images"
if [[ ! -s "$KERNEL_CONFIG" ]] || ! grep -q '^CONFIG_EXPERT=yfor image in bzImage rootfs.ext4; do
  if [[ ! -s "$IMAGE_DIR/$image" ]]; then
    echo "Required AetherOS image artifact is missing: $IMAGE_DIR/$image" >&2
    exit 5
  fi
done
(
  cd "$IMAGE_DIR"
  sha256sum bzImage rootfs.ext4 > SHA256SUMS
  sha256sum -c SHA256SUMS
)
echo "AetherOS Buildroot images verified in $IMAGE_DIR"
 "$KERNEL_CONFIG"; then
  echo "Built kernel config does not prove the EXPERT Kconfig dependency: $KERNEL_CONFIG" >&2
  exit 4
fi
if ! grep -q '^CONFIG_PREEMPT_RT=yfor image in bzImage rootfs.ext4; do
  if [[ ! -s "$IMAGE_DIR/$image" ]]; then
    echo "Required AetherOS image artifact is missing: $IMAGE_DIR/$image" >&2
    exit 5
  fi
done
(
  cd "$IMAGE_DIR"
  sha256sum bzImage rootfs.ext4 > SHA256SUMS
  sha256sum -c SHA256SUMS
)
echo "AetherOS Buildroot images verified in $IMAGE_DIR"
 "$KERNEL_CONFIG"; then
  echo "Built kernel config does not prove CONFIG_PREEMPT_RT=y: $KERNEL_CONFIG" >&2
  exit 4
fi
for image in bzImage rootfs.ext4; do
  if [[ ! -s "$IMAGE_DIR/$image" ]]; then
    echo "Required AetherOS image artifact is missing: $IMAGE_DIR/$image" >&2
    exit 5
  fi
done
(
  cd "$IMAGE_DIR"
  sha256sum bzImage rootfs.ext4 > SHA256SUMS
  sha256sum -c SHA256SUMS
)
echo "AetherOS Buildroot images verified in $IMAGE_DIR"
