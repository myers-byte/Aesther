#!/usr/bin/env bash
set -Eeuo pipefail
VERSION=v1.10.0
ASSET="virtctl-${VERSION}-linux-amd64"
EXPECTED_SHA256=a46a344917e7131c5bdebcc186804b16127b9b6606525e39beacfbb9e326e737
DEST_DIR="${AETHER_VIRTCTL_INSTALL_DIR:-$HOME/.local/bin}"
[[ "$(uname -s)" == "Linux" ]] || { echo "virtctl installer supports Linux hosts only" >&2; exit 2; }
[[ "$(uname -m)" == "x86_64" ]] || { echo "virtctl v1.10.0 installer asset is pinned for x86_64" >&2; exit 2; }
command -v curl >/dev/null 2>&1 || { echo "curl is required" >&2; exit 127; }
command -v sha256sum >/dev/null 2>&1 || { echo "sha256sum is required" >&2; exit 127; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl --fail --location --silent --show-error --retry 3 \
  "https://github.com/kubevirt/kubevirt/releases/download/${VERSION}/${ASSET}" \
  -o "$TMP/virtctl"
printf '%s  %s\n' "$EXPECTED_SHA256" "$TMP/virtctl" | sha256sum --check --status || {
  echo "virtctl release binary SHA-256 verification failed" >&2
  exit 1
}
install -d -m 0755 "$DEST_DIR"
install -m 0755 "$TMP/virtctl" "$DEST_DIR/virtctl"
"$DEST_DIR/virtctl" version
echo "Verified virtctl installed at $DEST_DIR/virtctl"
