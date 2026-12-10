#!/usr/bin/env bash
set -euo pipefail
OUT="${1:-build/aether-sbom.spdx.json}"
command -v syft >/dev/null 2>&1 || { echo "Syft is required. Install from https://github.com/anchore/syft" >&2; exit 2; }
mkdir -p "$(dirname "$OUT")"
syft dir:. -o "spdx-json=$OUT"
printf 'SBOM written to %s\n' "$OUT"
if command -v cosign >/dev/null 2>&1; then
  echo "Cosign is available; signing is intentionally not attempted without an explicit identity/key policy."
else
  echo "Cosign is not installed; SBOM is unsigned."
fi
