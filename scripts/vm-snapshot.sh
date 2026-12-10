#!/usr/bin/env bash
# Offline, operator-invoked QCOW2 backup/restore. Never operates on a live VM.
set -euo pipefail
QEMU_IMG="\${AETHER_QEMU_IMG:-qemu-img}"
DISK="\${AETHER_DISK:-build/aether-guest.qcow2}"
SNAP_DIR="\${AETHER_SNAPSHOT_DIR:-build/vm-snapshots}"
usage() { echo "Usage: bash scripts/vm-snapshot.sh create NAME | list | restore NAME RESTORE:NAME" >&2; exit 2; }
valid_name() { [[ "\$1" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\$ ]]; }
require_tools() {
  command -v "\$QEMU_IMG" >/dev/null || { echo "Missing qemu-img" >&2; exit 127; }
  command -v python3 >/dev/null || { echo "Missing python3" >&2; exit 127; }
}
require_qcow2() {
  [[ -f "\$DISK" ]] || { echo "Guest disk not found: \$DISK" >&2; exit 2; }
  "\$QEMU_IMG" info --output=json "\$DISK" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("format")=="qcow2" else 1)' || {
    echo "Refusing operation: guest disk must be a valid QCOW2 image" >&2; exit 2;
  }
}
require_vm_stopped() {
  local disk_real fd target pid
  disk_real="$(readlink -f "\$DISK")"
  for fd in /proc/[0-9]*/fd/*; do
    [[ -e "\$fd" ]] || continue
    target="$(readlink -f "\$fd" 2>/dev/null || true)"
    if [[ -n "\$target" && "\$target" == "\$disk_real" ]]; then
      pid="$(echo "\$fd" | cut -d/ -f3)"
      echo "Refusing operation: guest disk is open by PID \$pid; stop the VM first" >&2
      exit 3
    fi
  done
}
snapshot_path() { printf '%s/%s.qcow2' "\$SNAP_DIR" "\$1"; }
verify_snapshot() {
  local file="\$1" expected actual
  [[ -s "\$file" && -s "\$file.sha256" ]] || return 1
  expected="$(cat "\$file.sha256")"
  [[ "\$expected" =~ ^[a-f0-9]{64}\$ ]] || return 1
  actual="$(sha256sum "\$file" | awk '{print \$1}')"
  [[ "\$expected" == "\$actual" ]] || return 1
  "\$QEMU_IMG" check "\$file" >/dev/null 2>&1
}
create_snapshot() {
  local name="\$1" dest tmp digest
  valid_name "\$name" || { echo "Invalid snapshot name" >&2; exit 2; }
  dest="$(snapshot_path "\$name")"
  [[ ! -e "\$dest" && ! -e "\$dest.sha256" ]] || { echo "Snapshot already exists: \$name" >&2; exit 4; }
  tmp="$(mktemp "\$SNAP_DIR/.\$name.XXXXXX.qcow2")"
  trap 'rm -f "\$tmp" "\$tmp.sha256"' RETURN
  "\$QEMU_IMG" convert -O qcow2 -c "\$DISK" "\$tmp"
  "\$QEMU_IMG" check "\$tmp"
  [[ -s "\$tmp" ]] || { echo "Snapshot conversion produced an empty image" >&2; exit 5; }
  digest="$(sha256sum "\$tmp" | awk '{print \$1}')"
  printf '%s\n' "\$digest" > "\$tmp.sha256"
  mv "\$tmp" "\$dest"
  mv "\$tmp.sha256" "\$dest.sha256"
  trap - RETURN
  echo "Snapshot created and verified: \$dest"
}
[[ \$# -ge 1 ]] || usage
ACTION="\$1"
mkdir -p "\$SNAP_DIR"
case "\$ACTION" in
  list)
    found=0
    for file in "\$SNAP_DIR"/*.qcow2; do
      [[ -e "\$file" ]] || continue
      found=1
      name="$(basename "\$file" .qcow2)"
      if verify_snapshot "\$file"; then echo "VERIFIED \$name"; else echo "INVALID \$name"; fi
    done
    [[ \$found == 1 ]] || echo "No snapshots found."
    ;;
  create)
    [[ \$# == 2 ]] || usage
    require_tools
    exec 9>"\$DISK.aether-snapshot.lock"
    flock -n 9 || { echo "Another snapshot operation is active" >&2; exit 3; }
    require_qcow2
    require_vm_stopped
    create_snapshot "\$2"
    ;;
  restore)
    [[ \$# == 3 ]] || usage
    NAME="\$2"
    valid_name "\$NAME" || { echo "Invalid snapshot name" >&2; exit 2; }
    [[ "\$3" == "RESTORE:\$NAME" ]] || { echo "Explicit confirmation required: RESTORE:\$NAME" >&2; exit 6; }
    require_tools
    exec 9>"\$DISK.aether-snapshot.lock"
    flock -n 9 || { echo "Another snapshot operation is active" >&2; exit 3; }
    require_qcow2
    require_vm_stopped
    SOURCE="$(snapshot_path "\$NAME")"
    verify_snapshot "\$SOURCE" || { echo "Snapshot missing or integrity check failed: \$NAME" >&2; exit 5; }
    PRE="pre-restore-$(date -u +%Y%m%dT%H%M%SZ)"
    create_snapshot "\$PRE"
    RESTORE_TMP="$(mktemp "$(dirname "\$DISK")/.aether-restore.XXXXXX.qcow2")"
    trap 'rm -f "\$RESTORE_TMP"' EXIT
    "\$QEMU_IMG" convert -O qcow2 "\$SOURCE" "\$RESTORE_TMP"
    "\$QEMU_IMG" check "\$RESTORE_TMP"
    [[ -s "\$RESTORE_TMP" ]] || { echo "Restore candidate is empty" >&2; exit 5; }
    mv -f "\$RESTORE_TMP" "\$DISK"
    trap - EXIT
    "\$QEMU_IMG" check "\$DISK"
    echo "Restored \$NAME; previous disk preserved as \$PRE"
    ;;
  *) usage ;;
esac
