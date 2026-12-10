#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:?usage: restore-vm.sh BACKUP.qcow2 [DESTINATION.qcow2]}"
DEST="${2:-$ROOT/build/aether-guest.qcow2}"
[[ -f "$SRC" ]] || { echo "Backup not found: $SRC" >&2; exit 2; }
[[ ! -S "${AETHER_QMP_SOCKET:-$ROOT/build/aether-qmp.sock}" ]] || { echo "QMP socket exists; stop VM before restore." >&2; exit 3; }
command -v qemu-img >/dev/null || exit 2
qemu-img check "$SRC"
[[ ! -e "$DEST" ]] || { echo "Refusing to overwrite $DEST; move it aside explicitly." >&2; exit 4; }
mkdir -p "$(dirname "$DEST")"; qemu-img convert -p -O qcow2 "$SRC" "$DEST"; qemu-img check "$DEST"
echo "Restored offline disk to $DEST"
