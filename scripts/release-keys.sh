#!/usr/bin/env bash
# Create your release signing keys, on your own computer. Run it once and back the folder up offline.
# Whoever holds these keys can publish updates that phones and computers will accept as yours.
set -euo pipefail

folder="${1:-$HOME/aether-release-keys}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
for tool in keytool ssh-keygen openssl; do
  command -v "$tool" >/dev/null || { echo "$tool is not installed (keytool comes with Java)" >&2; exit 1; }
done
[[ ! -e "$folder" ]] || { echo "$folder already exists; your keys are not replaced" >&2; exit 1; }
umask 077
mkdir -p "$folder"

openssl rand -hex 24 > "$folder/android.password"
keytool -genkeypair -keystore "$folder/android.p12" -storetype PKCS12 -storepass:file "$folder/android.password" \
  -alias aether -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=AETHER" >/dev/null 2>&1
ssh-keygen -q -t ed25519 -N "" -C "aether release" -f "$folder/release"
printf 'aether-release namespaces="aether" %s\n' "$(cut -d' ' -f1,2 "$folder/release.pub")" > "$root/packaging/allowed-signers"

cat <<TEXT
Keys are in $folder. Back that folder up somewhere offline.

1. Give GitHub the keys. It cannot show them again once they are saved:
     gh secret set AETHER_ANDROID_KEYSTORE < <(base64 -w0 "$folder/android.p12")
     gh secret set AETHER_ANDROID_PASSWORD < "$folder/android.password"
     gh secret set AETHER_RELEASE_KEY < "$folder/release"
2. Commit packaging/allowed-signers. It holds only the public key.

The next release is signed with them.
TEXT
