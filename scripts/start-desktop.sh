#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [[ ! -x "$ROOT/.venv/bin/python" ]]; then python3 -m venv "$ROOT/.venv"; "$ROOT/.venv/bin/pip" install -e "$ROOT"; fi
if ! pgrep -af 'aether.api' >/dev/null; then
  (cd "$ROOT" && nohup "$ROOT/.venv/bin/python" -m aether.api >> "$ROOT/var/control-center.log" 2>&1 &)
fi
sleep 1
if command -v firefox >/dev/null; then firefox --new-window http://127.0.0.1:8787
elif command -v firefox-esr >/dev/null; then firefox-esr --new-window http://127.0.0.1:8787
else echo "Install Firefox or Chromium and open http://127.0.0.1:8787"; fi
