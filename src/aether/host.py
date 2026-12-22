import os
import platform
import shutil

from .capabilities import detect
from .guest_arch import host_arch


def snapshot():
    memory = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                k, v = line.split(":", 1)
                if k in ("MemTotal", "MemAvailable"):
                    memory[k] = int(v.strip().split()[0]) * 1024
    except OSError:
        pass
    try:
        load = list(os.getloadavg())
    except (AttributeError, OSError):
        load = None
    caps = detect()
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "load_average": load,
        "memory_bytes": memory,
        "capabilities": caps,
        "qemu": shutil.which("qemu-system-" + host_arch()),
        "qemu_img": shutil.which("qemu-img"),
        "kvm_device": caps["kvm"],
    }
