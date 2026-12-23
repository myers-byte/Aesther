"""Bounded read-only job workers. No shell or privileged execution is permitted."""

import os
import shutil
import threading
from typing import ClassVar

from .architecture import registry
from .host import snapshot as host_snapshot
from .resources import snapshot as resource_snapshot
from .vm import VMManager


def vm_preflight():
    base = VMManager().preflight()
    requested = os.environ.get("AETHER_ACCEL", "auto").lower()
    valid = requested in {"auto", "kvm", "tcg"}
    selected = "kvm" if requested in {"auto", "kvm"} and base["kvm_device"] else "tcg"
    ready = base["ready_for_kvm"] if requested == "kvm" else base["ready_for_tcg"]
    return {
        "qemu_binary": base["qemu"],
        "qemu_img_binary": base["qemu_img"],
        "guest_disk": base["disk"],
        "guest_disk_exists": base["disk_exists"],
        "kvm_accessible": base["kvm_device"],
        "requested_acceleration": requested,
        "acceleration_request_valid": valid,
        "selected_acceleration": selected,
        "ready": bool(valid and ready),
        "aetheros_ready": base.get("aetheros_ready", False),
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
    HANDLERS: ClassVar = {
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
        self._thread_lock = threading.Lock()
        self._next_worker_id = 0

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
            self.store.complete(job["id"], job["lease_token"], handler())
        except Exception as error:
            self.store.fail(job["id"], job["lease_token"], f"{type(error).__name__}: {error}")
        return True

    def _worker_loop(self):
        while not self.stop_event.is_set():
            if not self.run_once():
                self.stop_event.wait(self.poll_seconds)

    def reconcile(self):
        """Restore missing worker threads without duplicating live workers."""
        with self._thread_lock:
            if self.stop_event.is_set():
                return {
                    "ok": False,
                    "restarted": 0,
                    "alive": sum(thread.is_alive() for thread in self.threads),
                    "reason": "worker runner is stopping or stopped",
                }
            self.threads = [thread for thread in self.threads if thread.is_alive()]
            missing = max(0, self.workers - len(self.threads))
            for _ in range(missing):
                index = self._next_worker_id
                self._next_worker_id += 1
                thread = threading.Thread(
                    target=self._worker_loop,
                    name=f"aether-worker-{index}",
                    daemon=True,
                )
                thread.start()
                self.threads.append(thread)
            alive = [thread.name for thread in self.threads if thread.is_alive()]
            return {
                "ok": len(alive) == self.workers,
                "restarted": missing,
                "alive": len(alive),
                "workers": alive,
            }

    def start(self):
        return self.reconcile()

    def stop(self, timeout=2):
        with self._thread_lock:
            self.stop_event.set()
            threads = list(self.threads)
        for thread in threads:
            thread.join(timeout=timeout)
        with self._thread_lock:
            self.threads = [thread for thread in self.threads if thread.is_alive()]
