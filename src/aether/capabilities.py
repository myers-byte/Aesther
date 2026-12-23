"""Report real host capabilities; never fake unavailable hardware."""

import os
import platform
import shutil
from pathlib import Path


def detect():
    p = Path("/proc/cpuinfo")
    cpu = p.read_text(errors="ignore") if p.exists() else ""
    return {
        "architecture": platform.machine().lower(),
        "supported_arch": platform.machine().lower() in {"x86_64", "amd64", "aarch64", "arm64", "riscv64"},
        "kvm": Path("/dev/kvm").exists() and os.access("/dev/kvm", os.R_OK | os.W_OK),
        "qemu_x86_64": shutil.which("qemu-system-x86_64"),
        "qemu_aarch64": shutil.which("qemu-system-aarch64"),
        "qemu_img": shutil.which("qemu-img"),
        "libvirt": shutil.which("virsh"),
        "vfio": Path("/dev/vfio").exists(),
        "iommu": Path("/sys/kernel/iommu_groups").exists(),
        "nvidia": bool(shutil.which("nvidia-smi")),
        "rocm": bool(shutil.which("rocminfo") or Path("/opt/rocm").exists()),
        "vulkan": bool(shutil.which("vulkaninfo")),
        "ebpf_btf": Path("/sys/kernel/btf/vmlinux").exists(),
        "bpftrace": bool(shutil.which("bpftrace")),
        "realtime_kernel_hint": "PREEMPT_RT" in cpu or Path("/sys/kernel/realtime").exists(),
        "tpm": Path("/dev/tpm0").exists() or Path("/dev/tpmrm0").exists(),
    }
