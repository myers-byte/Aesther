#!/usr/bin/env bash
# Build the microkernel and the Lattice hypervisor.
# Needs Rust with the aarch64-unknown-none-softfloat target, and the device tree compiler (dtc).
set -euo pipefail
cd "$(dirname "$0")"
out="$PWD/target/aarch64-unknown-none-softfloat/release"
cargo build --release --locked -p aether-mk-user -p aether-lattice-guest
AETHER_MK_USER="$out/aether-mk-user" cargo build --release --locked -p aether-mk-kernel
if command -v dtc >/dev/null; then
  dtc -q -I dts -O dtb -o "$out/lattice.dtb" lattice/guest/linux.dts
  AETHER_MK_KERNEL="$out/aether-mk-kernel" AETHER_LATTICE_DTB="$out/lattice.dtb" \
    cargo build --release --locked -p aether-lattice
else
  echo "dtc is not installed, so the Lattice hypervisor was not built" >&2
fi
echo "$out/aether-mk-kernel"
