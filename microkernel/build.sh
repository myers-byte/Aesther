#!/usr/bin/env bash
# Build the microkernel, its live system and the Lattice hypervisor.
# Needs Rust with the aarch64-unknown-none-softfloat and wasm32-unknown-unknown targets, and dtc for Lattice.
set -euo pipefail
cd "$(dirname "$0")"
out="$PWD/target/aarch64-unknown-none-softfloat/release"
mkdir -p target/apps
for app in hello primes life mandelbrot guess; do
  rustc --edition 2021 --target wasm32-unknown-unknown --crate-type cdylib -O -C lto -C panic=abort -C strip=symbols \
    -C link-arg=--no-entry -C link-arg=-zstack-size=32768 -A static_mut_refs "apps/$app.rs" -o "target/apps/$app.wasm"
  export "APP_$app=$PWD/target/apps/$app.wasm"
done
cargo build --release --locked -p aether-mk-user -p aether-mk-system -p aether-lattice-guest
AETHER_MK_USER="$out/aether-mk-user" AETHER_MK_SYSTEM="$out/aether-mk-system" \
  cargo build --release --locked -p aether-mk-kernel
if command -v dtc >/dev/null; then
  dtc -q -I dts -O dtb -o "$out/lattice.dtb" lattice/guest/linux.dts
  AETHER_MK_KERNEL="$out/aether-mk-kernel" AETHER_LATTICE_DTB="$out/lattice.dtb" \
    cargo build --release --locked -p aether-lattice
else
  echo "dtc is not installed, so the Lattice hypervisor was not built" >&2
fi
echo "$out/aether-mk-kernel"
