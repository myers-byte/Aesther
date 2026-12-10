#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/build/supply-chain"
command -v syft >/dev/null || { echo 'syft not installed; use GitHub SBOM workflow.' >&2; exit 2; }
syft "dir:$ROOT" -o cyclonedx-json="$ROOT/build/supply-chain/aether.cdx.json"
if command -v cosign >/dev/null; then echo 'cosign available; signing still requires explicitly provisioned key or keyless identity.'; else echo 'cosign not installed; signing not performed.'; fi
