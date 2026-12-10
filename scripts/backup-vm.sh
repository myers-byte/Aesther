#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${AETHER_DISK:-$ROOT/build/aether-guest.qcow2}"
DEST="${1:-$ROOT/backups/$(date -u +%Y%m%dT%H%M%SZ).qcow2}"
[[ -f "$SRC" ]] || { echo "Disk not found: $SRC" >&2; exit 2; }
[[ ! -S "${AETHER_QMP_SOCKET:-$ROOT/build/aether-qmp.sock}" ]] || { echo "QMP socket exists; stop VM and confirm it is offline." >&2; exit 3; }
command -v qemu-img >/dev/null || exit 2
mkdir -p "$(dirname "$DEST")"
qemu-img check "$SRC"; qemu-img convert -p -O qcow2 "$SRC" "$DEST"; qemu-img check "$DEST"
echo "Offline backup created: $DEST"
