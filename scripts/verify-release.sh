#!/usr/bin/env bash
# Check downloaded release files: signed by the owner, and exactly what was built.
# Usage: scripts/verify-release.sh FOLDER
set -euo pipefail

folder="${1:?usage: scripts/verify-release.sh FOLDER}"
signers="${AETHER_ALLOWED_SIGNERS:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/packaging/allowed-signers}"
cd "$folder"
if [[ -s "$signers" && -s SHA256SUMS.sig ]]; then
  ssh-keygen -Y verify -f "$signers" -I aether-release -n aether -s SHA256SUMS.sig < SHA256SUMS >/dev/null \
    || { echo "The signature is WRONG. Do not use these files." >&2; exit 1; }
  echo "Signed by the release key"
elif [[ -s "$signers" ]]; then
  echo "This release should be signed, but its signature is missing. Do not use these files." >&2
  exit 1
else
  echo "Warning: this copy of AETHER has no release key, so only damage can be detected, not forgery" >&2
fi
sha256sum --check --ignore-missing --strict SHA256SUMS
