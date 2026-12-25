"""Job workers.

Workers run only the kinds in ``job_kinds``. None gives access to a host shell: commands
run inside a disposable VM branch, and file changes stay inside the private workspace.
"""

import contextlib
import os
import re
import shutil
import socket
import threading
import time
from pathlib import Path

from . import __version__, jobs, offsite, vulnerabilities
from .architecture import registry
from .host import snapshot as host_snapshot
from .registry_images import Registry
from .resources import snapshot as resource_snapshot
from .vm import VMManager
from .vmfleet import VMNotFoundError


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


class JobStopped(Exception):
    """Raised inside a handler that must stop. ``reason`` is cancelled, deadline, lost or shutdown."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class JobFailed(Exception):
    """The work ran and did not succeed. Its result is kept, and it is not tried again."""

    def __init__(self, message, result):
        super().__init__(message)
        self.result = result


class JobContext:
    """What a handler receives: its job, the services it may use and a way to notice it must stop."""

    POLL_SECONDS = 1.0
    HEARTBEAT_SECONDS = 15.0

    def __init__(self, runner, job, worker):
        self.runner, self.store, self.job, self.worker = runner, runner.store, job, worker
        self.stop_reason = None
        self._done = threading.Event()
        self._keeper = threading.Thread(target=self._keep, name=f"{worker}-lease", daemon=True)

    def __enter__(self):
        self._keeper.start()
        return self

    def __exit__(self, *_):
        self._done.set()
        self._keeper.join()

    def _keep(self):
        """Renew the lease and watch for cancellation while the handler works."""
        renewed = beat = time.monotonic()
        while self.stop_reason is None and not self._done.wait(self.POLL_SECONDS):
            now = time.monotonic()
            try:
                if self.store.cancel_requested(self.job["id"]):
                    self.stop_reason = "cancelled"
                elif self.job["deadline"] and time.time() >= self.job["deadline"]:
                    self.stop_reason = "deadline"
                elif now - renewed >= jobs.JOB_LEASE_SECONDS / 3:
                    if not self.store.renew(self.job["id"], self.job["lease_token"]):
                        self.stop_reason = "lost"
                    renewed = now
                if now - beat >= self.HEARTBEAT_SECONDS:
                    self.runner.beat(self.worker, self.job["id"])
                    beat = now
            except Exception as error:
                # The lease expires by itself if the database stays unavailable.
                print(f"aether-worker: lease upkeep failed for {self.job['id']}: {error}", flush=True)

    def check(self):
        """Handlers call this between steps."""
        if self.runner.stop_event.is_set():
            raise JobStopped("shutdown")
        if self.stop_reason:
            raise JobStopped(self.stop_reason)

    def save_progress(self, progress):
        if not self.store.save_progress(self.job["id"], self.job["lease_token"], progress):
            raise JobStopped("lost")


def _probe(function):
    return lambda context, payload: function()


def _workspace(operation):
    def handler(context, payload):
        return getattr(context.runner.service("workspace"), operation)(**payload)

    return handler


def meta_observe(context, payload):
    return {
        "host": host_snapshot(),
        "resources": resource_snapshot(),
        "recent_job_counts": context.store.stats()["counts"],
        "architecture_registry": registry()["counts"],
        "mode": "observe_only_no_adaptive_changes",
    }


def _source(timelines, checkpoint):
    found = timelines.find(checkpoint)
    return found["source"] if found else None


def _allow(context, vm_id, action):
    """Policies bind jobs as they bind the operator."""
    warden = context.runner.services.get("warden")
    if warden and vm_id:
        warden.allow(vm_id, action)


def image_fetch(context, payload):
    machines = context.runner.service("machines")
    return machines.images.fetch(payload["os"], machines.arch, context.check)


def image_import(context, payload):
    images = context.runner.service("machines").images
    if Path(payload["file"]).name != payload["file"]:
        raise ValueError("file must be a name inside images/incoming")
    return images.add(images.folder / "incoming" / payload["file"], payload["name"], raw=payload.get("raw", False))


def machine_up(context, payload):
    return context.runner.service("machines").up(payload["machine"], context.check)


def stack_up(context, payload):
    return context.runner.service("stacks").up(payload["stack"], context.check)


def _scan(context, vm_id):
    timelines = context.runner.service("timelines")
    return vulnerabilities.scan(lambda argv: timelines.run_in_guest(vm_id, argv, 60, context.check, keep=4 << 20))


def vm_scan(context, payload):
    return _scan(context, payload["vm"])


def vm_patch_trial(context, payload):
    """Update a copy, compare what is known about it before and after, and leave the choice to the operator."""
    timelines, vm_id = context.runner.service("timelines"), payload["vm"]
    check = timelines.validate_command(payload["check"]) if payload.get("check") else None
    checkpoint = branch = f"patch-{context.job['id'][:8]}"
    for action in ("checkpoint", "fork"):
        _allow(context, vm_id, action)
    if timelines.is_branch(branch):  # left by an attempt that crashed
        timelines.discard(branch, f"DISCARD:{branch}")
    if not timelines.find(checkpoint):
        timelines.checkpoint(vm_id, checkpoint)
    timelines.fork(checkpoint, branch)
    try:
        before = _scan(context, branch)
        update = timelines.run_in_branch(branch, ["/bin/sh", "-c", vulnerabilities.UPGRADE], 1800, context.check)
        if update["exit_code"] != 0:
            raise JobFailed("the updates did not install", update)
        after = _scan(context, branch)
        tested = timelines.run_in_branch(branch, check, 600, context.check) if check else None
        result = {"copy": branch, "before": before["vulnerabilities"], "after": after["vulnerabilities"]}
        result |= {"remaining": after["affected"], "check": tested, "confirmation": f"PROMOTE:{branch}"}
        if tested and tested["exit_code"] != 0:
            raise JobFailed("the updated copy failed your check", result)
        return result
    except BaseException:
        timelines.discard(branch, f"DISCARD:{branch}")
        raise


def offsite_copy(context, payload):
    if not re.fullmatch(r"\d+-(full|changes)\.qcow2", payload["file"]):
        raise ValueError("choose a backup from the list")
    folder = context.runner.service("machines").fleet.get(payload["vm"]).vm_dir / "disk-backups"
    return offsite.from_settings().put(
        folder / payload["file"], f"aether/{payload['vm']}/{payload['file']}", context.check
    )


def offsite_fetch(context, payload):
    found = re.fullmatch(r"aether/([a-z][a-z0-9-]*)/(\d+-(?:full|changes)\.qcow2)", payload["name"])
    if not found:
        raise ValueError("choose a copy from the list")
    folder = context.runner.service("machines").images.folder / "incoming"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {**offsite.from_settings().fetch(payload["name"], folder / f"{found[1]}-{found[2]}"), "folder": str(folder)}


def _registry(reference):
    user, password = (os.environ.get(f"AETHER_REGISTRY_{name}", "") for name in ("USER", "PASSWORD"))
    return Registry(reference, user, password)


def image_push(context, payload):
    images = context.runner.service("machines").images
    path = images.path(payload["image"])
    details = {key: images.list()[payload["image"]][key] for key in ("name", "kind", "disk_bytes")}
    return _registry(payload["to"]).push(path, images.verify(payload["image"]), details, context.check)


def image_pull(context, payload):
    images = context.runner.service("machines").images
    images.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = images.folder / f".pull-{context.job['id'][:8]}"
    try:
        pulled = _registry(payload["from"]).pull(target, images._room, context.check)
        return {**images.add(target, payload["name"], source=payload["from"]), "pulled": pulled["image"]}
    finally:
        target.unlink(missing_ok=True)


def plugin(context, payload):
    return context.runner.service("plugins").run(payload["name"], payload.get("data", {}), context.check)


def branch_command(context, payload):
    """Fork a checkpoint without a network, run one command in the copy and erase it, whatever happens."""
    timelines = context.runner.service("timelines")
    timeout = payload.get("timeout_s", 120)
    if not 1 <= timeout <= 3600:
        raise ValueError("timeout_s must be from 1 to 3600")
    command = timelines.validate_command(payload["command"])
    branch = "j-" + context.job["id"][:8]
    confirmation = "DISCARD:" + branch
    if timelines.is_branch(branch):  # left by an attempt that crashed
        timelines.discard(branch, confirmation)
    context.check()
    _allow(context, _source(timelines, payload["checkpoint"]), "fork")
    timelines.fork(payload["checkpoint"], branch, isolated=True)
    try:
        result = timelines.run_in_branch(branch, command, timeout, poll=context.check)
    finally:
        timelines.discard(branch, confirmation)
    if result["exit_code"] != 0:
        reason = "timed out" if result["timed_out"] else f"exited with {result['exit_code']}"
        raise JobFailed(f"the command {reason}", result)
    return result


def vm_checkpoint(context, payload):
    timelines = context.runner.service("timelines")
    if context.job["attempt"] > 1:
        existing = timelines.find(payload["name"])
        if existing and existing["source"] == payload["vm"]:
            return existing  # an earlier attempt finished but could not report it
    _allow(context, payload["vm"], "checkpoint")
    return timelines.checkpoint(payload["vm"], payload["name"])


def vm_teleport(context, payload):
    federation = context.runner.service("federation")
    if federation.teleport is None:
        raise ValueError("this machine keeps no checkpoints")
    _allow(context, _source(federation.teleport.timelines, payload["checkpoint"]), "teleport")
    return federation.teleport.send(
        federation, payload["machine"], payload["checkpoint"], context.check, context.save_progress
    )


def vm_when_broken(context, payload):
    timeout = payload.get("timeout_s", 60)
    if not 1 <= timeout <= 600:
        raise ValueError("timeout_s must be from 1 to 600")
    _allow(context, payload["vm"], "fork")
    return context.runner.service("timelines").when_broken(
        payload["vm"], payload["command"], timeout, context.check, prefix=f"b-{context.job['id'][:8]}-"
    )


def remote_job(context, payload):
    result = context.runner.service("federation").run(
        context, payload["kind"], payload.get("payload", {}), payload.get("machine")
    )
    if result["status"] != "completed":
        raise JobFailed(f"{result['machine']} reported: {result['error'] or result['status']}", result)
    return result


HANDLERS = {
    "host_snapshot": _probe(host_snapshot),
    "vm_preflight": _probe(vm_preflight),
    "capacity_estimate": _probe(resource_snapshot),
    "gaming_preflight": _probe(gaming_preflight),
    "meta_observe": meta_observe,
    "workspace_list": _workspace("list"),
    "workspace_read": _workspace("read"),
    "workspace_write": _workspace("write"),
    "workspace_delete": _workspace("delete"),
    "workspace_restore": _workspace("restore"),
    "queue_backup": lambda context, payload: context.store.backup(),
    "branch_command": branch_command,
    "remote_job": remote_job,
    "vm_teleport": vm_teleport,
    "image_fetch": image_fetch,
    "image_import": image_import,
    "machine_up": machine_up,
    "vm_when_broken": vm_when_broken,
    "vm_checkpoint": vm_checkpoint,
    "stack_up": stack_up,
    "vm_scan": vm_scan,
    "vm_patch_trial": vm_patch_trial,
    "offsite_copy": offsite_copy,
    "offsite_fetch": offsite_fetch,
    "image_push": image_push,
    "image_pull": image_pull,
    "plugin": plugin,
}
# These wait for other machines, so they have their own workers. Sharing them could leave two
# machines waiting for each other for ever.
WAITING_KINDS = (
    *("remote_job", "vm_teleport", "image_fetch", "image_import", "image_push", "image_pull", "machine_up"),
    *("stack_up", "vm_scan", "vm_patch_trial", "offsite_copy", "offsite_fetch"),
)
# Repeating these cannot succeed: the request itself is wrong.
PERMANENT = (ValueError, VMNotFoundError)


class JobRunner:
    IDLE_HEARTBEAT_SECONDS = 15.0

    def __init__(self, store, workers=1, poll_seconds=0.5, kinds=None, **services):
        self.store, self._kinds = store, kinds
        self.services = services
        self.workers = max(1, min(int(workers), 16))
        self.poll_seconds = max(0.1, float(poll_seconds))
        self.stop_event = threading.Event()
        self.threads = []
        self._thread_lock = threading.Lock()
        self._next_worker_id = 0

    @property
    def kinds(self):
        return tuple(self._kinds or (kind for kind in HANDLERS if kind not in WAITING_KINDS))

    def service(self, name):
        if self.services.get(name) is None:
            raise ValueError(f"this worker has no {name} service")
        return self.services[name]

    def beat(self, worker, job_id=None):
        self.store.heartbeat(worker, __version__, sorted(self.kinds), job_id)

    def run_once(self, worker="worker"):
        job = self.store.claim(worker, self.kinds)
        if job is None:
            return False
        key = job["id"], job["lease_token"]
        try:
            tracer = self.services.get("tracer")
            span = tracer.span(f"job {job['kind']}", job=job["id"]) if tracer else contextlib.nullcontext()
            with span, JobContext(self, job, worker) as context:
                result = HANDLERS[job["kind"]](context, job["payload"])
            self.store.complete(*key, result)
        except JobStopped as stopped:
            if stopped.reason == "shutdown":
                self.store.release(*key)
            elif stopped.reason != "lost":
                # The store records this as cancelled when a cancellation was requested.
                reason = "cancelled by request" if stopped.reason == "cancelled" else "deadline passed while running"
                self.store.fail(*key, reason, permanent=True)
        except JobFailed as error:
            self.store.fail(*key, str(error), permanent=True, result=error.result)
        except Exception as error:
            self.store.fail(*key, f"{type(error).__name__}: {error}", permanent=isinstance(error, PERMANENT))
        return True

    def _worker_loop(self):
        worker = f"{socket.gethostname()}:{os.getpid()}:{threading.current_thread().name}"
        beat = None
        while not self.stop_event.is_set():
            try:
                if beat is None or time.monotonic() - beat >= self.IDLE_HEARTBEAT_SECONDS:
                    self.beat(worker)
                    beat = time.monotonic()
                if self.run_once(worker):
                    beat = None  # show at once that this worker is free again
                    continue
            except Exception as error:
                # A full disk or locked database must not end the worker; health checks report it.
                print(f"aether-worker: {type(error).__name__}: {error}", flush=True)
            self.stop_event.wait(self.poll_seconds)
        self.store.deregister(worker)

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
