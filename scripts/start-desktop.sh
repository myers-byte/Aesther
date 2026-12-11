#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="$ROOT/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  python3 -m venv "$ROOT/.venv"
  "$ROOT/.venv/bin/pip" install -e "$ROOT"
fi
mkdir -p "$ROOT/var"
API_URL="${AETHER_DESKTOP_URL:-http://127.0.0.1:8787}"
if ! pgrep -af '[a]ether.api' >/dev/null 2>&1; then
  (cd "$ROOT" && nohup "$PYTHON" -m aether.api >>"$ROOT/var/control-center.log" 2>&1 &)
fi
api_ready=0
for _ in $(seq 1 30); do
  if curl --fail --silent "$API_URL/api/health" >/dev/null 2>&1; then
    api_ready=1
    break
  fi
  sleep 1
done
[[ "$api_ready" == "1" ]] || { echo "AETHER Control Center API did not become healthy" >&2; tail -n 80 "$ROOT/var/control-center.log" >&2; exit 1; }
BROWSER="$(command -v firefox-esr || command -v firefox || true)"
[[ -n "$BROWSER" ]] || { echo "Firefox is not installed" >&2; exit 1; }
"$BROWSER" --new-window "$API_URL" >>"$ROOT/var/browser.log" 2>&1 &
browser_ready=0
for _ in $(seq 1 20); do
  if pgrep -x firefox-esr >/dev/null 2>&1 || pgrep -x firefox >/dev/null 2>&1; then
    browser_ready=1
    break
  fi
  sleep 1
done
[[ "$browser_ready" == "1" ]] || { echo "Firefox did not start" >&2; tail -n 80 "$ROOT/var/browser.log" >&2; exit 1; }
