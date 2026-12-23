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
  actual_version="$(git -C "$BUILDROOT" describe --tags --exact-match 2>/dev/null || true)"
  [[ "$actual_version" == "$BUILDROOT_VERSION" ]] || fail "existing Buildroot checkout is not pinned to $BUILDROOT_VERSION (found: ${actual_version:-unknown}); remove build/buildroot and retry"
fi

JOBS="${AETHER_BUILD_JOBS:-$(nproc)}"
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || fail "AETHER_BUILD_JOBS must be a positive integer"
make -C "$BUILDROOT" -j"$JOBS" BR2_EXTERNAL="$EXTERNAL" aether_x86_64_defconfig
make -C "$BUILDROOT" -j"$JOBS" BR2_EXTERNAL="$EXTERNAL"

# TCG boot acceptance talks to the guest agent. The aether-control package installs
# and enables it, so verify the assembled target rather than editing it after the
# filesystem image has already been written.
TARGET_ROOT="$BUILDROOT/output/target"
QGA_UNIT="$TARGET_ROOT/etc/systemd/system/qemu-guest-agent.service"
QGA_BIN="$TARGET_ROOT/usr/bin/qemu-ga"
[[ -s "$QGA_UNIT" ]] || fail "QEMU Guest Agent systemd unit is missing: $QGA_UNIT"
[[ -x "$QGA_BIN" ]] || fail "QEMU Guest Agent executable is missing: $QGA_BIN"
[[ -L "$TARGET_ROOT/etc/systemd/system/multi-user.target.wants/qemu-guest-agent.service" ]] || fail "QEMU Guest Agent was not enabled for multi-user.target"

IMAGE_DIR="$BUILDROOT/output/images"
mapfile -t kernel_configs < <(find "$BUILDROOT/output/build" -mindepth 2 -maxdepth 2 -type f -path '*/linux-*/.config' -print)
[[ "${#kernel_configs[@]}" -eq 1 ]] || fail "expected exactly one configured Linux kernel, found ${#kernel_configs[@]}"
KERNEL_CONFIG="${kernel_configs[0]}"

# Kconfig drops unmet symbols without an error, so check the ones a guest cannot run without.
for symbol in PCI VIRTIO_PCI VIRTIO_BLK VIRTIO_NET VIRTIO_CONSOLE PACKET KVM; do
  grep -qx "CONFIG_$symbol=y" "$KERNEL_CONFIG" || fail "final kernel .config dropped CONFIG_$symbol"
done
while read -r line; do
  grep -qx "$line" "$KERNEL_CONFIG" || fail "the kernel dropped $line"
done < <(grep -h '^CONFIG_' "$EXTERNAL/kernel/aether-guest.fragment"; grep -hE '^CONFIG_(CRYPTO|TCG)_' "$EXTERNAL/board/aether/linux.config")
grep -qx 'CONFIG_EXPERT=y' "$KERNEL_CONFIG" || fail "final kernel .config does not contain CONFIG_EXPERT=y"
grep -qx 'CONFIG_PREEMPT_RT=y' "$KERNEL_CONFIG" || {
  echo "Final kernel configuration did not enable PREEMPT_RT: $KERNEL_CONFIG" >&2
  grep -E '^(CONFIG_EXPERT|CONFIG_PREEMPT|CONFIG_PREEMPT_RT)=|^# CONFIG_PREEMPT_RT' "$KERNEL_CONFIG" >&2 || true
  fail "PREEMPT_RT was requested but not selected by Kconfig"
}

for image in bzImage rootfs.ext4; do
  [[ -s "$IMAGE_DIR/$image" ]] || fail "required image artifact is missing: $IMAGE_DIR/$image"
done

(
  cd "$IMAGE_DIR"
  sha256sum bzImage rootfs.ext4 > SHA256SUMS
  sha256sum -c SHA256SUMS
)

# The image contains GPL software, so publish its source and licence texts with it.
make -C "$BUILDROOT" BR2_EXTERNAL="$EXTERNAL" legal-info
tar -C "$BUILDROOT/output/legal-info" --exclude='./host-*' -cf "$IMAGE_DIR/third-party-source.tar" .

echo "PASS: AetherOS Buildroot kernel and rootfs artifacts verified."
echo "Kernel config: $KERNEL_CONFIG"
echo "Image directory: $IMAGE_DIR"
echo "NOTE: PREEMPT_RT config acceptance is not a hard-real-time latency certification."
