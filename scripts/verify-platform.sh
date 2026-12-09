#!/usr/bin/env bash
set -euo pipefail
echo "AETHER-VM Ω³ host verification"; printf 'Architecture: '; uname -m
for t in qemu-system-x86_64 qemu-system-aarch64 qemu-img virsh podman docker vulkaninfo nvidia-smi rocminfo bpftrace bpftool cyclictest; do command -v "$t" >/dev/null 2>&1 && echo "FOUND $t" || echo "MISSING $t"; done
[[ -r /dev/kvm && -w /dev/kvm ]] && echo "KVM usable" || echo "KVM unavailable: TCG fallback"
[[ -d /dev/vfio ]] && echo "VFIO device node present" || echo "VFIO unavailable"
[[ -d /sys/kernel/iommu_groups ]] && echo "IOMMU groups present" || echo "IOMMU unavailable"
[[ -e /sys/kernel/realtime ]] && echo "PREEMPT_RT reported" || echo "PREEMPT_RT not confirmed"
[[ -e /dev/tpm0 || -e /dev/tpmrm0 ]] && echo "TPM present" || echo "TPM unavailable"
