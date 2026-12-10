#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
case "${1:-status}" in
 status) python3 "$ROOT/scripts/vm-control.py" status;;
 snapshot) [[ -n "${2:-}" ]] || { echo 'snapshot name required' >&2; exit 2; }; python3 "$ROOT/scripts/vm-control.py" snapshot-create "$2";;
 restore) [[ -n "${2:-}" ]] || { echo 'snapshot name required' >&2; exit 2; }; echo 'WARNING: restore rewinds guest disk state.'; read -r -p 'Type RESTORE to continue: ' answer; [[ "$answer" == RESTORE ]] || exit 1; python3 "$ROOT/scripts/vm-control.py" snapshot-restore "$2";;
 *) echo 'Usage: digital-twin.sh status|snapshot NAME|restore NAME' >&2; exit 2;;
esac
