#!/usr/bin/env bash
set -euo pipefail
BROWSER="${BROWSER:-chromium}"
PROFILE="${AETHER_BROWSER_PROFILE:-$HOME/.local/share/aether/browser}"
mkdir -p "$PROFILE"
case "$BROWSER" in
 chromium) BIN="$(command -v chromium || command -v chromium-browser || true)"; [[ -n "$BIN" ]] || { echo 'Install Chromium first.' >&2; exit 2; }; exec "$BIN" --user-data-dir="$PROFILE" --no-first-run "$@";;
 firefox) BIN="$(command -v firefox || true)"; [[ -n "$BIN" ]] || { echo 'Install Firefox first.' >&2; exit 2; }; exec "$BIN" --no-remote --profile "$PROFILE" "$@";;
 *) echo 'BROWSER must be chromium or firefox' >&2; exit 2;;
esac
