"""Bounded read-only job workers. No shell or privileged execution is permitted."""
import os
import shutil
import threading
from pathlib import Path

from .host import snapshot as host_snapshot
from .resources import snapshot as resource_snapshot
from .architecture import registry


def vm_preflight():
    qemu = shutil.which(os.environ.get("AETHER_QEMU", "qemu-system-x86_64"))
    qemu_img = shutil.which("qemu-img")
    disk = Path(os.environ.get("AETHER_DISK", "build/aether-guest.qcow2"))
    kvm = Path("/dev/kvm")
    kvm_accessible = kvm.exists() and os.access(kvm, os.R_OK | os.W_OK)
    requested = os.environ.get("AETHER_ACCEL", "auto").lower()
    request_valid = requested in {"auto", "kvm", "tcg"}
    selected = "kvm" if requested in {"auto", "kvm"} and kvm_accessible else "tcg"
    return {
        "qemu_binary": qemu,
        "qemu_img_binary": qemu_img,
        "guest_disk": str(disk),
        "guest_disk_exists": disk.is_file(),
        "kvm_accessible": kvm_accessible,
        "requested_acceleration": requested,
        "acceleration_request_valid": request_valid,
        "selected_acceleration": selected,
        "ready": bool(request_valid and qemu and qemu_img and disk.is_file()
                      and (requested != "kvm" or kvm_accessible)),
        "execution": "preflight_only_no_vm_started",
    }


def gaming_preflight():
    tools = {
        "vulkaninfo": shutil.which("vulkaninfo"),
        "gamescope": shutil.which("gamescope"),
        "gamemoderun": shutil.which("gamemoderun"),
        "mangohud": shutil.which("mangohud"),
        "steam": shutil.which("steam"),
        "wine": shutil.which("wine"),
    }
    vulkan_ready = bool(tools["vulkaninfo"])
    session_ready = bool(tools["gamescope"] or tools["gamemoderun"])
    return {
        "tools": tools,
        "vulkan_diagnostic_available": vulkan_ready,
        "gaming_session_tools_available": session_ready,
        "ready": vulkan_ready and session_ready,
        "execution": "read_only_preflight_no_settings_changed",
    }


class JobRunner:
    HANDLERS = {
        "host_snapshot": host_snapshot,
        "vm_preflight": vm_preflight,
        "capacity_estimate": resource_snapshot,
        "gaming_preflight": gaming_preflight,
    }

    def __init__(self, store, workers=1, poll_seconds=0.5):
        self.store = store
        self.workers = max(1, min(int(workers), 4))
        self.poll_seconds = max(0.1, float(poll_seconds))
        self.stop_event = threading.Event()
        self.threads = []

    def meta_observe(self):
        jobs = self.store.list()
        counts = {}
        for item in jobs:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        return {
            "host": host_snapshot(),
            "resources": resource_snapshot(),
            "recent_job_counts": counts,
            "architecture_registry": registry()["counts"],
            "mode": "observe_only_no_adaptive_changes",
        }

    def run_once(self):
        job = self.store.claim()
        if job is None:
            return False
        try:
            handler = self.meta_observe if job["kind"] == "meta_observe" else self.HANDLERS[job["kind"]]
            self.store.complete(job["id"], handler())
        except Exception as error:
            self.store.fail(job["id"], f"{type(error).__name__}: {error}")
        return True

    def _worker_loop(self):
        while not self.stop_event.is_set():
            if not self.run_once():
                self.stop_event.wait(self.poll_seconds)

    def start(self):
        if self.threads:
            return
        for index in range(self.workers):
            thread = threading.Thread(
                target=self._worker_loop,
                name=f"aether-worker-{index}",
                daemon=True,
            )
            thread.start()
            self.threads.append(thread)

    def stop(self, timeout=2):
        self.stop_event.set()
        for thread in self.threads:
            thread.join(timeout=timeout)
        self.threads.clear()
