#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILDROOT="$ROOT/build/buildroot"
IMAGE_DIR="$BUILDROOT/output/images"
JOBS="${AETHER_BUILD_JOBS:-$(nproc)}"
fail() { echo "AetherOS TCG kernel gate: $*" >&2; exit 1; }
[[ -d "$BUILDROOT/output/build" ]] || fail "Buildroot output is missing; run os/build-os.sh first"
[[ -s "$IMAGE_DIR/bzImage" ]] || fail "the production PREEMPT_RT bzImage is missing"
mapfile -t configs < <(find "$BUILDROOT/output/build" -mindepth 2 -maxdepth 2 -type f -path '*/linux-*/.config' -print)
[[ "${#configs[@]}" -eq 1 ]] || fail "expected exactly one configured Buildroot Linux kernel, found ${#configs[@]}"
KERNEL_DIR="$(dirname "${configs[0]}")"
RT_CONFIG="$KERNEL_DIR/.config"
CROSS_COMPILE="$BUILDROOT/output/host/bin/x86_64-buildroot-linux-gnu-"
[[ -x "${CROSS_COMPILE}gcc" ]] || fail "Buildroot cross compiler not found: ${CROSS_COMPILE}gcc"
[[ -x "$KERNEL_DIR/scripts/config" ]] || fail "kernel scripts/config helper is missing"
# Build acceptance out-of-tree so the production RT config and bzImage stay intact.
cp "$RT_CONFIG" "$IMAGE_DIR/linux-rt.config"
grep -qx 'CONFIG_PREEMPT_RT=y' "$IMAGE_DIR/linux-rt.config" || fail "production kernel config is not PREEMPT_RT"
grep -Eq '^CONFIG_KVM=(m|y)$' "$IMAGE_DIR/linux-rt.config" || fail "production kernel config lost KVM support"
RT_IMAGE_SHA_BEFORE="$(sha256sum "$IMAGE_DIR/bzImage" | awk '{print $1}')"
TCG_BUILD_DIR="$BUILDROOT/output/aether-tcg-kernel"
mkdir -p "$TCG_BUILD_DIR"
cp "$RT_CONFIG" "$TCG_BUILD_DIR/.config"
"$KERNEL_DIR/scripts/config" --file "$TCG_BUILD_DIR/.config" \
  --disable PREEMPT_RT --disable KVM --disable KVM_INTEL --disable KVM_AMD \
  --enable BLOCK --enable PCI --enable VIRTIO --enable VIRTIO_PCI --enable VIRTIO_BLK \
  --enable VIRTIO_CONSOLE --enable EXT4_FS --enable SERIAL_8250 --enable SERIAL_8250_CONSOLE
make -C "$KERNEL_DIR" O="$TCG_BUILD_DIR" ARCH=x86_64 CROSS_COMPILE="$CROSS_COMPILE" olddefconfig
grep -qx '# CONFIG_PREEMPT_RT is not set' "$TCG_BUILD_DIR/.config" || fail "TCG kernel unexpectedly retained PREEMPT_RT"
grep -qx '# CONFIG_KVM is not set' "$TCG_BUILD_DIR/.config" || fail "TCG kernel unexpectedly retained KVM"
for option in CONFIG_BLOCK CONFIG_PCI CONFIG_VIRTIO CONFIG_VIRTIO_PCI CONFIG_VIRTIO_BLK CONFIG_VIRTIO_CONSOLE CONFIG_EXT4_FS CONFIG_SERIAL_8250 CONFIG_SERIAL_8250_CONSOLE; do
  grep -qx "$option=y" "$TCG_BUILD_DIR/.config" || fail "TCG kernel is missing required built-in boot option: $option=y"
done
make -C "$KERNEL_DIR" O="$TCG_BUILD_DIR" ARCH=x86_64 CROSS_COMPILE="$CROSS_COMPILE" -j"$JOBS" bzImage
TCG_IMAGE="$TCG_BUILD_DIR/arch/x86/boot/bzImage"
[[ -s "$TCG_IMAGE" ]] || fail "TCG-compatible kernel image was not produced"
install -m 0644 "$TCG_IMAGE" "$IMAGE_DIR/bzImage.tcg"
cp "$TCG_BUILD_DIR/.config" "$IMAGE_DIR/linux-tcg.config"
RT_IMAGE_SHA_AFTER="$(sha256sum "$IMAGE_DIR/bzImage" | awk '{print $1}')"
[[ "$RT_IMAGE_SHA_BEFORE" == "$RT_IMAGE_SHA_AFTER" ]] || fail "production PREEMPT_RT/KVM bzImage changed during TCG acceptance build"
echo "PASS: isolated TCG acceptance kernel built with built-in virtio rootfs and serial drivers; production PREEMPT_RT/KVM bzImage remains unchanged."
 "$IMAGE_DIR/linux-rt.config" || fail "production kernel config lost KVM support"
RT_IMAGE_SHA_BEFORE="$(sha256sum "$IMAGE_DIR/bzImage" | awk '{print $1}')"
TCG_BUILD_DIR="$BUILDROOT/output/aether-tcg-kernel"
mkdir -p "$TCG_BUILD_DIR"
cp "$RT_CONFIG" "$TCG_BUILD_DIR/.config"
"$KERNEL_DIR/scripts/config" --file "$TCG_BUILD_DIR/.config" \
  --disable PREEMPT_RT --disable KVM --disable KVM_INTEL --disable KVM_AMD \
  --enable BLOCK --enable PCI --enable VIRTIO --enable VIRTIO_PCI --enable VIRTIO_BLK \
  --enable VIRTIO_CONSOLE --enable EXT4_FS --enable SERIAL_8250 --enable SERIAL_8250_CONSOLE
make -C "$KERNEL_DIR" O="$TCG_BUILD_DIR" ARCH=x86_64 CROSS_COMPILE="$CROSS_COMPILE" olddefconfig
grep -qx '# CONFIG_PREEMPT_RT is not set' "$TCG_BUILD_DIR/.config" || fail "TCG kernel unexpectedly retained PREEMPT_RT"
grep -qx '# CONFIG_KVM is not set' "$TCG_BUILD_DIR/.config" || fail "TCG kernel unexpectedly retained KVM"
for option in CONFIG_BLOCK CONFIG_PCI CONFIG_VIRTIO CONFIG_VIRTIO_PCI CONFIG_VIRTIO_BLK CONFIG_VIRTIO_CONSOLE CONFIG_EXT4_FS CONFIG_SERIAL_8250 CONFIG_SERIAL_8250_CONSOLE; do
  grep -qx "$option=y" "$TCG_BUILD_DIR/.config" || fail "TCG kernel is missing required built-in boot option: $option=y"
done
make -C "$KERNEL_DIR" O="$TCG_BUILD_DIR" ARCH=x86_64 CROSS_COMPILE="$CROSS_COMPILE" -j"$JOBS" bzImage
TCG_IMAGE="$TCG_BUILD_DIR/arch/x86/boot/bzImage"
[[ -s "$TCG_IMAGE" ]] || fail "TCG-compatible kernel image was not produced"
install -m 0644 "$TCG_IMAGE" "$IMAGE_DIR/bzImage.tcg"
cp "$TCG_BUILD_DIR/.config" "$IMAGE_DIR/linux-tcg.config"
RT_IMAGE_SHA_AFTER="$(sha256sum "$IMAGE_DIR/bzImage" | awk '{print $1}')"
[[ "$RT_IMAGE_SHA_BEFORE" == "$RT_IMAGE_SHA_AFTER" ]] || fail "production PREEMPT_RT/KVM bzImage changed during TCG acceptance build"
echo "PASS: isolated TCG acceptance kernel built with built-in virtio rootfs and serial drivers; production PREEMPT_RT/KVM bzImage remains unchanged."
