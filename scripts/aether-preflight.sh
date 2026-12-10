#!/usr/bin/env bash
set -euo pipefail
echo "AETHER host preflight"
for tool in python3 qemu-system-x86_64 qemu-img; do
  if command -v "$tool" >/dev/null 2>&1; then printf 'FOUND  %s: %s\n' "$tool" "$(command -v "$tool")"; else printf 'MISSING %s\n' "$tool"; fi
done
if [[ -r /dev/kvm && -w /dev/kvm ]]; then echo "KVM: accessible"; else echo "KVM: unavailable (TCG fallback)"; fi
python3 - <<'PY'
import os, platform
print("Architecture:", platform.machine())
print("Logical CPUs:", os.cpu_count())
try: print("Load average:", os.getloadavg())
except (AttributeError, OSError): print("Load average: unavailable")
PY
