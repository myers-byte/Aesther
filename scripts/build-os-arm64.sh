#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILDROOT="$ROOT/build/buildroot-arm64"
EXTERNAL="$ROOT/os/buildroot-external"
BUILDROOT_VERSION="2025.02.1"
fail() { echo "AetherOS ARM64 build gate: $*" >&2; exit 1; }
[[ -s "$EXTERNAL/configs/aether_aarch64_defconfig" ]] || fail "missing ARM64 defconfig"
[[ -s "$EXTERNAL/board/aether/linux-aarch64.config" ]] || fail "missing ARM64 kernel config"
grep -qx 'CONFIG_ARM64=y' "$EXTERNAL/board/aether/linux-aarch64.config" || fail "ARM64 kernel architecture is not selected"
grep -qx 'CONFIG_PREEMPT_RT=y' "$EXTERNAL/kernel/aether-rt.fragment" || fail "PREEMPT_RT fragment is missing"
mkdir -p "$ROOT/build"
if [[ -e "$BUILDROOT" && ! -d "$BUILDROOT/.git" ]]; then
  # actions/cache restores the download cache before the source checkout exists,
  # creating BUILDROOT/dl. Preserve that cache while creating the pinned checkout.
  if [[ -d "$BUILDROOT/dl" ]] && [[ -z "$(find "$BUILDROOT" -mindepth 1 -maxdepth 1 ! -name dl -print -quit)" ]]; then
    cached_dl="$ROOT/build/.buildroot-dl-cache-$$"
    mv "$BUILDROOT/dl" "$cached_dl"
    rmdir "$BUILDROOT"
    if ! git clone --depth 1 --branch "$BUILDROOT_VERSION" https://github.com/buildroot/buildroot.git "$BUILDROOT"; then
      mkdir -p "$BUILDROOT"
      mv "$cached_dl" "$BUILDROOT/dl"
      fail "could not clone pinned Buildroot $BUILDROOT_VERSION; restored download cache"
    fi
    mkdir -p "$BUILDROOT/dl"
    cp -a "$cached_dl"/. "$BUILDROOT/dl"/
    rm -rf "$cached_dl"
  else
    fail "existing Buildroot directory contains data outside the download cache; refusing to delete it"
  fi
fi
if [[ ! -d "$BUILDROOT/.git" ]]; then
  git clone --depth 1 --branch "$BUILDROOT_VERSION" https://github.com/buildroot/buildroot.git "$BUILDROOT"
else
  actual="$(git -C "$BUILDROOT" describe --tags --exact-match 2>/dev/null || true)"
  [[ "$actual" == "$BUILDROOT_VERSION" ]] || fail "Buildroot checkout must be $BUILDROOT_VERSION (found ${actual:-unknown})"
fi
JOBS="${AETHER_BUILD_JOBS:-$(nproc)}"
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || fail "AETHER_BUILD_JOBS must be a positive integer"
make -C "$BUILDROOT" -j"$JOBS" BR2_EXTERNAL="$EXTERNAL" aether_aarch64_defconfig
CONFIG_FILE="$BUILDROOT/.config"
grep -qx 'BR2_PACKAGE_AETHER_CONTROL=y' "$CONFIG_FILE" || fail "AETHER control package is not enabled"
grep -qx 'BR2_PACKAGE_PYTHON3_SSL=y' "$CONFIG_FILE" || fail "Python SSL module is required by the AETHER API"
grep -qx 'BR2_PACKAGE_PYTHON3_SQLITE=y' "$CONFIG_FILE" || fail "Python SQLite module is required by the AETHER job store"
make -C "$BUILDROOT" -j"$JOBS" BR2_EXTERNAL="$EXTERNAL"
IMAGE_DIR="$BUILDROOT/output/images"
mapfile -t configs < <(find "$BUILDROOT/output/build" -mindepth 2 -maxdepth 2 -type f -path '*/linux-*/.config' -print)
[[ "${#configs[@]}" -eq 1 ]] || fail "expected one configured Linux kernel, found ${#configs[@]}"
KCONFIG="${configs[0]}"
while read -r line; do
  grep -qx "$line" "$KCONFIG" || fail "the kernel dropped $line"
done < <(grep -h '^CONFIG_' "$EXTERNAL/kernel/aether-guest.fragment"; grep -h '^CONFIG_CRYPTO_' "$EXTERNAL/board/aether/linux-aarch64.config")
grep -qx 'CONFIG_ARM64=y' "$KCONFIG" || fail "final kernel config is not ARM64"
grep -qx 'CONFIG_PREEMPT_RT=y' "$KCONFIG" || fail "final ARM64 kernel config did not select PREEMPT_RT"
# Kconfig drops unmet symbols without an error, so check the ones a guest cannot run without.
for symbol in PCI PCI_HOST_GENERIC VIRTIO_PCI VIRTIO_BLK VIRTIO_NET VIRTIO_CONSOLE PACKET; do
  grep -qx "CONFIG_$symbol=y" "$KCONFIG" || fail "final ARM64 kernel config dropped CONFIG_$symbol"
done
[[ -s "$IMAGE_DIR/Image" ]] || fail "missing ARM64 Linux Image"
[[ -s "$IMAGE_DIR/rootfs.ext4" ]] || fail "missing ARM64 rootfs.ext4"
(
  cd "$IMAGE_DIR"
  sha256sum Image rootfs.ext4 > SHA256SUMS
  sha256sum -c SHA256SUMS
)
# The image contains GPL software, so publish its source and licence texts with it.
make -C "$BUILDROOT" BR2_EXTERNAL="$EXTERNAL" legal-info
tar -C "$BUILDROOT/output/legal-info" --exclude='./host-*' -cf "$IMAGE_DIR/third-party-source.tar" .

echo "PASS: AetherOS ARM64 kernel and rootfs artifacts verified."
echo "Kernel config: $KCONFIG"
