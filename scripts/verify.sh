#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
echo '[AETHER] host verification'; uname -a
for t in qemu-system-x86_64 qemu-img python3 make; do command -v "$t" || echo "MISSING: $t"; done
if [[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]]; then echo 'KVM usable'; else echo 'KVM unavailable; use TCG'; fi
for p in /sys/kernel/realtime /sys/kernel/btf/vmlinux /sys/kernel/iommu_groups /dev/vfio; do [[ -e "$p" ]] && echo "present $p" || echo "absent $p"; done
python3 -m compileall -q src tests
find scripts os -name '*.sh' -type f -print0 | xargs -0 -r -n1 bash -n
