#!/usr/bin/env bash
set -euo pipefail
check(){ if command -v "$1" >/dev/null 2>&1; then printf 'OK   %s: %s\n' "$1" "$(command -v "$1")"; else printf 'MISS %s\n' "$1"; fi; }
for tool in python3 qemu-system-x86_64 qemu-img docker git make; do check "$tool"; done
if [[ -r /dev/kvm && -w /dev/kvm ]]; then echo "OK   /dev/kvm accessible"; else echo "INFO /dev/kvm unavailable; QEMU TCG fallback required"; fi
if [[ -e /dev/vfio/vfio ]]; then echo "INFO VFIO device node present; group and device validation still required"; else echo "INFO VFIO not available"; fi
