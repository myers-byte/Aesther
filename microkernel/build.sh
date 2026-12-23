#!/usr/bin/env bash
# Build the microkernel image. Needs Rust with the aarch64-unknown-none-softfloat target.
set -euo pipefail
cd "$(dirname "$0")"
cargo build --release --locked -p aether-mk-user
AETHER_MK_USER="$PWD/target/aarch64-unknown-none-softfloat/release/aether-mk-user" \
  cargo build --release --locked -p aether-mk-kernel
echo "$PWD/target/aarch64-unknown-none-softfloat/release/aether-mk-kernel"
