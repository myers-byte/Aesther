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
[[ "${#configs[@]}" -eq 1 ]] || fail "expected exactly one configured Linux kernel, found ${#configs[@]}"
KERNEL_DIR="$(dirname "${configs[0]}")"
CONFIG="$KERNEL_DIR/.config"
CROSS_COMPILE="$BUILDROOT/output/host/bin/x86_64-buildroot-linux-gnu-"
[[ -x "${CROSS_COMPILE}gcc" ]] || fail "Buildroot cross compiler not found: ${CROSS_COMPILE}gcc"

# Preserve the production RT kernel and its exact config as release artifacts.
cp "$CONFIG" "$IMAGE_DIR/linux-rt.config"
grep -qx 'CONFIG_PREEMPT_RT=y' "$IMAGE_DIR/linux-rt.config" || fail "production kernel config is not PREEMPT_RT"
grep -qx 'CONFIG_KVM=m' "$IMAGE_DIR/linux-rt.config" || fail "production kernel config lost KVM support"
grep -qx 'CONFIG_KVM_INTEL=m' "$IMAGE_DIR/linux-rt.config" || fail "production kernel config lost Intel KVM support"
grep -qx 'CONFIG_KVM_AMD=m' "$IMAGE_DIR/linux-rt.config" || fail "production kernel config lost AMD KVM support"

# This script temporarily changes Buildroot's in-tree kernel .config to build
# a TCG-only acceptance kernel. Restore the exact production config on every
# exit path so later incremental builds do not inherit the CI-only settings.
restore_production_config() {
  cp "$IMAGE_DIR/linux-rt.config" "$CONFIG"
}
trap restore_production_config EXIT

# TCG cannot emulate the invariant-TSC capability required by Linux KVM on
# PREEMPT_RT. Build a separate CI-only kernel for userspace/guest-agent boot
# acceptance; never replace or relabel the production RT/KVM kernel.
"$KERNEL_DIR/scripts/config" --file "$CONFIG" --disable PREEMPT_RT --disable KVM --disable KVM_INTEL --disable KVM_AMD
make -C "$KERNEL_DIR" ARCH=x86_64 CROSS_COMPILE="$CROSS_COMPILE" olddefconfig
grep -qx '# CONFIG_PREEMPT_RT is not set' "$CONFIG" || fail "TCG kernel unexpectedly retained PREEMPT_RT"
grep -qx '# CONFIG_KVM is not set' "$CONFIG" || fail "TCG kernel unexpectedly retained KVM"
make -C "$KERNEL_DIR" ARCH=x86_64 CROSS_COMPILE="$CROSS_COMPILE" -j"$JOBS" bzImage
TCG_IMAGE="$KERNEL_DIR/arch/x86/boot/bzImage"
[[ -s "$TCG_IMAGE" ]] || fail "TCG-compatible kernel image was not produced"
install -m 0644 "$TCG_IMAGE" "$IMAGE_DIR/bzImage.tcg"
cp "$CONFIG" "$IMAGE_DIR/linux-tcg.config"
echo "PASS: separate TCG acceptance kernel built; production PREEMPT_RT/KVM bzImage remains unchanged."
echo "PASS: original production kernel .config will be restored before this gate exits."
