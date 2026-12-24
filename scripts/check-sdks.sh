#!/usr/bin/env bash
# Start a control plane and run every client library against it.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
port="${PORT:-18787}"
export AETHER_URL="http://127.0.0.1:$port" AETHER_OPERATOR_TOKEN="sdk-check" CARGO_TARGET_DIR="$work/rust"
AETHER_DATA_DIR="$work/data" AETHER_API_PORT="$port" PYTHONPATH="$root/src" python3 -m aether.api > "$work/log" 2>&1 &
server=$!
trap 'kill "$server"; wait "$server" 2>/dev/null || true; rm -rf "$work"' EXIT
for _ in $(seq 60); do curl -fs "$AETHER_URL/api/health" >/dev/null && break; sleep 0.5; done

(cd "$root/sdk/typescript" && node --experimental-strip-types --no-warnings check.ts "$AETHER_URL" "$AETHER_OPERATOR_TOKEN")
(cd "$root/sdk/go" && go vet ./... && go test -count=1 ./... && echo "PASS: Go")
(cd "$root/sdk/rust" && cargo test --quiet && echo "PASS: Rust")
cc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined "$root/sdk/c/check.c" -o "$work/c" -lcurl
"$work/c"
c++ -std=c++17 -Wall -Wextra -Werror -fsanitize=address,undefined "$root/sdk/cpp/check.cpp" -o "$work/cpp" -lcurl
"$work/cpp"
sbcl --script "$root/sdk/commonlisp/check.lisp"
if python3 -c 'import ansible' 2>/dev/null; then
  found="$(PYTHONPATH="$root/src" ansible localhost -M "$root/sdk/ansible/library" -m aether_machine --check \
    -a "{\"machine\": {\"name\": \"web\", \"os\": \"debian\"}, \"url\": \"$AETHER_URL\", \"token\": \"$AETHER_OPERATOR_TOKEN\"}" 2>/dev/null)"
  grep -q '"create web"' <<<"$found" || { echo "$found"; exit 1; }
  echo "PASS: Ansible"
fi
