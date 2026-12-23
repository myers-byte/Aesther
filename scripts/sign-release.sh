#!/usr/bin/env bash
# Sign the Android app and the list of release files. Usage: scripts/sign-release.sh FOLDER APK
# Reads KEYSTORE (base64), PASSWORD and RELEASE_KEY, made by scripts/release-keys.sh.
set -euo pipefail

folder="$1"
apk="$2"
signers="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/packaging/allowed-signers"
fail() { echo "$*" >&2; exit 1; }
umask 077
private="$(mktemp -d)"
trap 'rm -rf "$private"' EXIT

if [[ -n "${KEYSTORE:-}" && -n "${PASSWORD:-}" ]]; then
  base64 -d <<<"$KEYSTORE" > "$private/android.p12"
  signer="${APKSIGNER:-$(find "$ANDROID_HOME/build-tools" -name apksigner | sort -V | tail -1)}"
  export PASSWORD
  "$signer" sign --ks "$private/android.p12" --ks-key-alias aether --ks-pass env:PASSWORD "$apk"
  "$signer" verify --print-certs "$apk" | head -2
  rm -f "$apk.idsig"
else
  echo "::warning::No Android key, so the app keeps a throwaway signature and phones will not accept later updates to it"
fi

(cd "$folder" && rm -f SHA256SUMS SHA256SUMS.sig && sha256sum -- * > "$private/SHA256SUMS" && cat "$private/SHA256SUMS" > SHA256SUMS)
if [[ -n "${RELEASE_KEY:-}" ]]; then
  [[ -s "$signers" ]] || fail "packaging/allowed-signers is missing; commit it so people can check the signature"
  printf '%s\n' "$RELEASE_KEY" > "$private/key"
  ssh-keygen -q -Y sign -f "$private/key" -n aether "$folder/SHA256SUMS"
elif [[ -s "$signers" ]]; then
  fail "This repository promises signed releases, but AETHER_RELEASE_KEY is not set"
else
  echo "::warning::No release key, so the files are listed but not signed"
fi
chmod 644 "$folder"/SHA256SUMS*
"$(dirname "${BASH_SOURCE[0]}")/verify-release.sh" "$folder"
