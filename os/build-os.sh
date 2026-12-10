#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARCH="${AETHER_ARCH:-x86_64}"
case "$ARCH" in
  x86_64) DEFCONFIG=aether_x86_64_defconfig;;
  aarch64) DEFCONFIG=aether_aarch64_defconfig;;
  riscv64) DEFCONFIG=aether_riscv64_defconfig;;
  *) echo "Unsupported AETHER_ARCH=$ARCH (x86_64|aarch64|riscv64)" >&2; exit 2;;
esac
mkdir -p "$ROOT/build"
if [[ ! -d "$ROOT/build/buildroot" ]]; then
  git clone --depth 1 --branch 2025.02.1 https://github.com/buildroot/buildroot.git "$ROOT/build/buildroot"
fi
make -C "$ROOT/build/buildroot" BR2_EXTERNAL="$ROOT/os/buildroot-external" "$DEFCONFIG"
make -C "$ROOT/build/buildroot" BR2_EXTERNAL="$ROOT/os/buildroot-external"
