#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/build"
if [[ ! -d "$ROOT/build/buildroot" ]]; then git clone --depth 1 --branch 2025.02.1 https://github.com/buildroot/buildroot.git "$ROOT/build/buildroot"; fi
make -C "$ROOT/build/buildroot" BR2_EXTERNAL="$ROOT/os/buildroot-external" aether_x86_64_defconfig
make -C "$ROOT/build/buildroot" BR2_EXTERNAL="$ROOT/os/buildroot-external"
