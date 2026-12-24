#!/usr/bin/env bash
# Check every state of the models in spec/. Each is also checked with its safeguard switched off, and must then
# fail: a model that cannot fail proves nothing.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../spec"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
jar="${TLA_TOOLS:-$work/tla2tools.jar}"
if [[ ! -s "$jar" ]]; then
  curl -fsSL --retry 5 https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar -o "$jar"
fi
echo "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88  $jar" | sha256sum --check --quiet

run() { java -XX:+UseParallelGC -cp "$jar" tlc2.TLC -workers auto -metadir "$work/$1" -config "$2" "$1.tla" > "$work/log" 2>&1; }
for pair in Jobs:CheckLease Replace:Recovers Policy:ChecksLedger; do
  model="${pair%%:*}" safeguard="${pair##*:}"
  run "$model" "$model.cfg" || { cat "$work/log"; exit 1; }
  echo "ok: $model: $(grep -oE '[0-9]+ distinct states found' "$work/log" | tail -1), no fault"
  sed "s/$safeguard = TRUE/$safeguard = FALSE/" "$model.cfg" > "$work/broken.cfg"
  if run "$model" "$work/broken.cfg"; then echo "FAIL: $model passes without $safeguard" >&2; exit 1; fi
  grep -qE "is violated|was violated|violated\." "$work/log" || { cat "$work/log"; exit 1; }
  echo "ok: $model without $safeguard: $(grep -m1 violated "$work/log" | sed 's/^Error: //')"
done
