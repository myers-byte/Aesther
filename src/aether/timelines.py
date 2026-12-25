"""Live branching for local QEMU guests.

A checkpoint captures a running guest's memory, devices and disk. Branches resume
from it as ordinary fleet guests: they map the checkpoint's memory copy-on-write
and use a disk overlay, so each one costs only what it changes. A trial runs one
candidate command per branch and ranks the results; promoting a branch moves its
live state into the original guest without a reboot.
"""

import base64
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from .guest_agent import GuestAgentClient, GuestAgentError
from .guest_features import can_protect_memory
from .vm import VMError, plain_console
from .vmfleet import VMFleetError, VMNotFoundError

# QEMU's own name for main memory on each board; state only loads into a block of the same name.
RAM_BLOCKS = {"q35": "pc.ram", "virt": "mach-virt.ram"}
MAX_CHECKPOINTS = 32
MAX_CANDIDATES = 4
MAX_OUTPUT = 4096
MIGRATION_TIMEOUT = 600
BRANCH_FILE = "branch.json"
PAUSE_S = 120  # pausing waits for the guest's disk writes, and a busy guest on a slow disk can have many
# The guest agent is sandboxed read-only on some systems, so commands run as their own transient service.
AS_SERVICE = ["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--"]
# A device section in QEMU's saved state: its kind, number, name, instance 0 and version 1. The clock's 8 bytes follow.
CLOCK_SECTION = re.compile(rb"\x04.{4}\x08kvmclock\0\0\0\0\0\0\0\x01", re.S)
NOT_STARTED = "Failed to start transient service unit:"
REFUSED = "This guest's own security settings refuse commands from its agent"


class TimelineError(VMError):
    pass


def _digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _clock_at(path, reach):
    """Where a saved KVM guest's clock is in the last ``reach`` bytes of ``path``, or ``None``."""
    size = path.stat().st_size
    start = max(0, size - reach)
    with path.open("rb") as stream:
        stream.seek(start)
        found = [match.end() for match in CLOCK_SECTION.finditer(stream.read())]
    if len(found) > 1:
        raise TimelineError("The saved state holds more than one clock")
    return start + found[0] if found else None


def _keep_clock(original, copy):
    """Put the guest's own clock into device state that a guest which never ran has written.

    QEMU reads KVM's clock again when it saves. In the guest that only prepares a checkpoint that clock began a moment
    ago, so time in a copy would stand still until it had caught up with the original's.
    """
    reach = copy.stat().st_size + (1 << 20)  # devices come last, after all of memory
    source, target = _clock_at(original, reach), _clock_at(copy, reach)
    if source is None and target is None:
        return  # an emulated guest has no such clock
    if source is None or target is None:
        raise TimelineError("The guest's clock is missing from its saved state")
    with original.open("rb") as stream, copy.open("r+b") as out:
        stream.seek(source)
        out.seek(target)
        out.write(stream.read(8))


def _manifest_digest(manifest):
    body = {key: value for key, value in manifest.items() if key != "digest"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _write_json(path, value):
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    os.replace(tmp, path)


def _qemu_img(*args, timeout=600):
    tool = shutil.which("qemu-img")
    if not tool:
        raise TimelineError("qemu-img is not installed")
    try:
        return subprocess.run([tool, *map(str, args)], check=True, capture_output=True, text=True, timeout=timeout)
    except subprocess.SubprocessError as error:
        detail = (getattr(error, "stderr", "") or str(error)).strip()
        raise TimelineError("qemu-img failed: " + detail[-500:]) from error


def _overlay(path, backing):
    partial = Path(path).with_name(f".{Path(path).name}.partial")
    _qemu_img("create", "-f", "qcow2", "-F", "qcow2", "-b", backing, partial)
    os.replace(partial, path)


def rewrite_command(
    argv, *, disk, new_disk, state_dir, agent_socket, ram, share, keep_forwards, isolated=False, protect=False
):
    """Turn a running guest's command line into one that resumes its state elsewhere.

    Devices must match exactly for the state to load, so only host-side paths, the
    memory backend and loopback port forwards change.
    """
    result, items = [], iter(argv)
    memory = block = None
    for item in items:
        if item == "-S":
            continue
        if item in ("-qmp", "-incoming"):
            next(items)
            continue
        if item == "-object":
            value = next(items)
            if not value.startswith("memory-backend-file,"):
                result += [item, value]
            continue
        result.append(item)
        if item == "-machine":
            value = re.sub(r",memory-backend=[^,]+", "", next(items))
            block = RAM_BLOCKS.get(value.split(",")[0])
            if block is None:
                raise TimelineError(f"branching does not support the {value!r} machine")
            result.append(f"{value},memory-backend={block}")
        elif item == "-m":
            memory = next(items)
            result.append(memory)
        elif item == "-drive":
            value = next(items)
            result.append(value.replace(f"file={disk},", f"file={new_disk},", 1))
        elif item == "-serial":
            next(items)
            result.append(f"file:{state_dir / 'default.serial.log'}")
        elif item == "-chardev":
            result.append(re.sub(r"path=[^,]+", lambda _: f"path={agent_socket}", next(items)))
        elif item == "-netdev":
            value = next(items).replace(",restrict=on", "")
            if value.startswith("stream,"):  # a private network; the switch gives a copy no cable
                result.append(re.sub(r"path=[^,]+", lambda _: f"path={Path(agent_socket).parent / 'net.sock'}", value))
                continue
            if not keep_forwards:
                value = re.sub(r",hostfwd=[^,]+", "", value)
            result.append(value + ",restrict=on" if isolated else value)
    if memory is None or block is None:
        raise TimelineError("the running guest's command line is not one AETHER started")
    if not any(item.startswith(f"file={new_disk},if=virtio,format=qcow2") for item in result):
        raise TimelineError("the running guest does not use its recorded disk")
    backend = (
        f"memory-backend-file,id={block},size={memory}M,mem-path={ram},share={'on' if share else 'off'},"
        "x-use-canonical-path-for-ramblock-id=off"
    )
    if protect and not share:
        # Otherwise QEMU punches holes in the checkpoint's file when the guest gives memory back.
        backend += ",readonly=on,rom=off"
    return [*result, "-object", backend, "-incoming", "defer", "-S"]


def rank(results):
    """Order candidates: passing first, then fastest."""
    return sorted(results, key=lambda item: (not item["passed"], item.get("duration_s", float("inf"))))


class Timelines:
    def __init__(self, fleet):
        self.fleet = fleet
        self.root = fleet.default_manager.vm_dir / "checkpoints"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.trial_file = self.root / "trials.json"
        self._trial_lock = threading.Lock()

    # --- names, storage and locks -------------------------------------------

    def _checkpoint_dir(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name):
            raise TimelineError("Checkpoint name must be lowercase letters, digits or hyphens (48 characters max)")
        return self.root / name

    def _load(self, name, verify=True):
        base = self._checkpoint_dir(name)
        try:
            manifest = json.loads((base / "manifest.json").read_text())
        except FileNotFoundError:
            raise VMNotFoundError("Checkpoint does not exist: " + name) from None
        except (OSError, json.JSONDecodeError):
            raise TimelineError("Checkpoint manifest is unreadable: " + name) from None
        if manifest.get("digest") != _manifest_digest(manifest):
            raise TimelineError("Checkpoint manifest failed its integrity check: " + name)
        if verify:
            for filename, expected in manifest["files"].items():
                if not (base / filename).is_file() or _digest(base / filename) != expected:
                    raise TimelineError(f"Checkpoint {name} failed its integrity check: {filename}")
        return manifest

    @contextmanager
    def _fleet_lock(self):
        with (self.fleet.root / ".fleet.lock").open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _branch_info(self, vm_id):
        """Return a guest's branch record, or ``None`` when it is an original guest."""
        if vm_id == "default":
            return None
        path = self.fleet.root / self.fleet.validate_id(vm_id) / BRANCH_FILE
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:
            return None

    # --- QEMU state transfer ------------------------------------------------

    @staticmethod
    def _uri(manager, path, incoming):
        """QEMU 8.2 added direct file transfer; older versions pipe through ``cat``."""
        version = manager._qmp("query-version")["qemu"]
        if (version["major"], version["minor"]) >= (8, 2):
            return f"file:{path}"
        quoted = "'" + str(path).replace("'", "'\\''") + "'"
        return f"exec:cat < {quoted}" if incoming else f"exec:cat > {quoted}"

    @staticmethod
    def _wait_transfer(manager):
        deadline = time.monotonic() + MIGRATION_TIMEOUT
        while time.monotonic() < deadline:
            info = manager._qmp("query-migrate", timeout=30)
            status = info.get("status")
            if status == "completed":
                return
            if status in ("failed", "cancelled"):
                raise TimelineError("QEMU could not transfer guest state: " + info.get("error-desc", status))
            time.sleep(0.05)
        raise TimelineError("QEMU state transfer timed out")

    def _save(self, manager, path, device_only=False):
        manager._qmp("migrate-set-parameters", {"max-bandwidth": 1 << 40})
        self._share_memory(manager, device_only)
        manager._qmp("migrate", {"uri": self._uri(manager, path, False)}, timeout=30)
        self._wait_transfer(manager)

    @staticmethod
    def _share_memory(manager, enabled):
        """Choose whether saved state omits shared memory. Both ends must agree, and branches inherit the setting."""
        capability = {"capability": "x-ignore-shared", "state": enabled}
        manager._qmp("migrate-set-capabilities", {"capabilities": [capability]})

    @staticmethod
    def _quit(manager):
        """End a guest process immediately; callers have already saved its state."""
        state = manager._read()
        pid, ticks = state.get("pid"), state.get("proc_start_ticks")
        if not pid:
            return
        try:
            manager._qmp("quit")
        except VMError:
            pass
        if not manager._wait_for_process_exit(pid, ticks, 10):
            if manager._proc_info(pid)[0] == ticks:
                os.kill(pid, signal.SIGKILL)
            if not manager._wait_for_process_exit(pid, ticks, 5):
                raise TimelineError("The guest process did not exit")
        manager._read()  # records the stopped state

    def _launch(self, manager, manifest, base, disk, *, device_state, share=False, forwards=None, isolated=False):
        """Start QEMU from saved state and leave it paused with that state loaded."""
        command = rewrite_command(
            manifest["command"],
            disk=manifest["source_disk"],
            new_disk=disk,
            state_dir=manager.vm_dir,
            agent_socket=manager.agent_dir / "agent.sock",
            ram=base / "ram.img",
            share=share,
            keep_forwards=False,
            isolated=isolated,
            protect=can_protect_memory(manifest["command"][0]),
        )
        if forwards:
            command[command.index("-netdev") + 1] = forwards
        _, agent_socket = manager._guest_agent_args()
        extra = {
            "guest_agent_socket": agent_socket,
            "host_forwards": manager._network_args()[1] if forwards else [],
            "resumed_from": manifest["name"],
        }
        manager._launch_unlocked(
            command,
            manifest["accelerator"],
            manifest["memory_mib"],
            manifest["cpus"],
            disk,
            manifest["boot_mode"],
            extra,
        )
        try:
            self._share_memory(manager, device_state)
            source = base / ("device.state" if device_state else "stream.state")
            manager._qmp("migrate-incoming", {"uri": self._uri(manager, source, True)}, timeout=30)
            self._wait_transfer(manager)
        except Exception:
            self._quit(manager)
            raise

    # --- checkpoints --------------------------------------------------------

    def checkpoint(self, vm_id, name, resume=True):
        """Capture a running guest. It pauses only while its state is written. ``resume`` is false for a crashed one."""
        final = self._checkpoint_dir(name)
        if final.exists():
            raise TimelineError("Checkpoint already exists: " + name)
        if len(self._names()) >= MAX_CHECKPOINTS:
            raise TimelineError(f"Checkpoint limit reached ({MAX_CHECKPOINTS}); delete one first")
        manager = self.fleet.get(vm_id)
        work = self.root / f".{name}.partial"
        try:
            work.mkdir(mode=0o700)
        except FileExistsError:
            raise TimelineError("An interrupted checkpoint needs inspection: " + str(work)) from None
        try:
            manifest = manager._locked_call(self._capture, manager, vm_id, name, work, resume)
            self._seed(manifest, work)
            manifest["files"] = {item: _digest(work / item) for item in ("ram.img", "device.state", "disk.qcow2")}
            manifest["digest"] = _manifest_digest(manifest)
            _write_json(work / "manifest.json", manifest)
            os.replace(work, final)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        return self._describe(manifest)

    def _capture(self, manager, vm_id, name, work, resume=True):
        state = manager._read()
        if state.get("status") != "running":
            raise TimelineError("Only a running guest can be checkpointed")
        if state.get("branch_blockers"):
            raise TimelineError("This guest cannot be branched while it uses: " + ", ".join(state["branch_blockers"]))
        disk = Path(state["disk"])
        needed = 2 * state["memory_mib"] * 1024 * 1024 + disk.stat().st_blocks * 512
        if shutil.disk_usage(self.root).free < needed:
            raise TimelineError(f"A checkpoint of this guest needs up to {needed >> 20} MiB of free disk space")
        # The verified process is the only reliable record of the devices it was started with.
        command = plain_console(
            [part.decode() for part in Path(f"/proc/{state['pid']}/cmdline").read_bytes().split(b"\0")[:-1]]
        )
        info = self._branch_info(vm_id)
        parent = (info or {}).get("checkpoint") or state.get("resumed_from")
        agent = manager.guest_agent("guest-ping")["available"]
        started = time.monotonic()
        try:
            manager._qmp("stop", timeout=PAUSE_S)
            self._save(manager, work / "stream.state")
            # The transfer flushed and released the disk, so this copy matches the saved memory.
            subprocess.run(
                ["cp", "--reflink=auto", "--sparse=always", str(disk), str(work / "disk.qcow2")],
                check=True,
                capture_output=True,
                timeout=600,
            )
        finally:
            if resume:
                manager._qmp("cont", timeout=PAUSE_S)
        return {
            "schema": "aether.checkpoint.v1",
            "name": name,
            "source": vm_id,
            "parent": parent,
            "parent_digest": self._load(parent, verify=False)["digest"] if parent in self._names() else None,
            "created_at": time.time(),
            "pause_ms": round((time.monotonic() - started) * 1000),
            "command": command,
            "source_disk": str(disk),
            "boot_mode": state["boot_mode"],
            "accelerator": state["accelerator"],
            "memory_mib": state["memory_mib"],
            "cpus": state["cpus"],
            "agent": agent,
        }

    def _seed(self, manifest, work):
        """Convert the saved stream into a memory image that branches can map directly."""
        # Unix socket paths are limited to about 100 bytes, so this short-lived guest runs from a short path.
        with tempfile.TemporaryDirectory(prefix="aether-") as scratch:
            manager = type(self.fleet.default_manager)(vm_dir=scratch, disk=Path(scratch) / "seed.qcow2")
            _overlay(manager.disk, work / "disk.qcow2")
            self._launch(manager, manifest, work, manager.disk, device_state=False, share=True)
            try:
                self._save(manager, work / "device.state", device_only=True)
            finally:
                self._quit(manager)
        _keep_clock(work / "stream.state", work / "device.state")
        (work / "stream.state").unlink()

    def _names(self):
        return sorted(path.parent.name for path in self.root.glob("*/manifest.json") if path.parent.name[0] != ".")

    @staticmethod
    def _describe(manifest):
        keys = ("name", "source", "parent", "created_at", "pause_ms", "memory_mib", "cpus", "boot_mode", "digest")
        return {key: manifest[key] for key in keys}

    def _users(self, name):
        """Names of guests and checkpoints whose disks are layered on this checkpoint."""
        target = str(self.root / name / "disk.qcow2")
        disks = {item["id"]: item.get("disk") for item in self.fleet.list_instances()["instances"]}
        disks |= {other: str(self.root / other / "disk.qcow2") for other in self._names() if other != name}
        users = []
        for user, disk in disks.items():
            if not disk or not Path(disk).is_file():
                continue
            info = json.loads(_qemu_img("info", "-U", "--output=json", disk).stdout)
            if info.get("full-backing-filename") == target:
                users.append(user)
        return users

    def delete_checkpoint(self, name, confirmation):
        if confirmation != "DELETE:" + str(name):
            raise TimelineError(f"Delete confirmation must exactly match DELETE:{name}")
        self._load(name, verify=False)
        with self._fleet_lock():
            users = self._users(name)
            if users:
                raise TimelineError("Checkpoint is still in use by " + ", ".join(users))
            shutil.rmtree(self._checkpoint_dir(name))
        return {"deleted": name}

    # --- branches -----------------------------------------------------------

    def fork(self, name, branch_id, isolated=False):
        """Resume a checkpoint as a new fleet guest. An isolated branch has no network, not even to this host."""
        branch_id = self.fleet.validate_id(branch_id)
        manifest = self._load(name)
        started = time.monotonic()
        with self._fleet_lock():
            target = self.fleet.root / branch_id
            if branch_id == "default" or target.exists():
                raise VMFleetError("VM instance already exists: " + branch_id)
            if self.fleet.list_instances()["count"] >= self.fleet.max_instances:
                raise VMFleetError(f"VM fleet capacity reached ({self.fleet.max_instances})")
            self.fleet._admit_start(branch_id, manifest["memory_mib"], manifest["cpus"])
            target.mkdir(mode=0o700)
            try:
                _write_json(
                    target / BRANCH_FILE, {"checkpoint": name, "source": manifest["source"], "created_at": time.time()}
                )
                manager = self.fleet.get(branch_id)
                # Same location a cold start uses, so a stopped branch can be booted again.
                disk = (
                    manager.vm_dir / "aetheros-overlay.qcow2"
                    if manifest["boot_mode"] == "aetheros-image"
                    else manager.disk
                )
                manager._locked_call(self._resume_into, manager, manifest, disk, isolated=isolated)
            except BaseException:
                shutil.rmtree(target, ignore_errors=True)
                raise
        return {
            "id": branch_id,
            "checkpoint": name,
            "status": "running",
            "fork_ms": round((time.monotonic() - started) * 1000),
        }

    def _resume_into(self, manager, manifest, disk, forwards=None, isolated=False):
        base = self.root / manifest["name"]
        _overlay(disk, base / "disk.qcow2")
        self._launch(manager, manifest, base, disk, device_state=True, forwards=forwards, isolated=isolated)
        manager._qmp("cont", timeout=PAUSE_S)
        if manifest["agent"]:
            self._set_clock(manager)

    @staticmethod
    def _set_clock(manager):
        """A resumed guest still believes it is checkpoint time, so correct it.

        The agent sets the clock at once, then may spend ten seconds writing it to a hardware clock. Only the
        first part matters, so this does not wait for the answer.
        """
        try:
            GuestAgentClient(manager.agent_dir / "agent.sock", timeout=1).exchange(
                "guest-set-time", {"time": time.time_ns()}
            )
        except GuestAgentError:
            pass

    def source_of(self, vm_id):
        """The guest a branch was made from, or ``None``."""
        info = self._branch_info(vm_id)
        return info["source"] if info else None

    def is_branch(self, vm_id):
        return self._branch_info(vm_id) is not None

    def find(self, name):
        """Describe a checkpoint, or return ``None`` when there is none by that name."""
        return self._describe(self._load(name, verify=False)) if name in self._names() else None

    def validate_command(self, command):
        return self._argv(command, "command")

    def usage(self, vm_id):
        """Measure what a branch has changed since it was forked."""
        info = self._branch_info(vm_id)
        if info is None:
            raise TimelineError(f"{vm_id} is not a branch")
        state = self.fleet.get(vm_id).status()
        result = {"id": vm_id, "status": state["status"], **info, "disk_changed_bytes": 0}
        disk = Path(state["disk"])
        if disk.is_file():
            result["disk_changed_bytes"] = disk.stat().st_blocks * 512
        if state.get("pid"):
            result.update(self._memory_usage(state["pid"]))
        return result

    @staticmethod
    def _memory_usage(pid):
        """Split a branch's mapped guest memory into its own pages and those shared with the checkpoint."""
        own = mapped = 0
        inside = False
        try:
            lines = Path(f"/proc/{pid}/smaps").read_text().splitlines()
        except OSError:
            return {}
        for line in lines:
            if re.match(r"[0-9a-f]+-[0-9a-f]+ ", line):
                inside = line.endswith("/ram.img")
            elif inside and line.startswith("Rss:"):
                mapped += int(line.split()[1]) * 1024
            elif inside and line.startswith("Anonymous:"):
                own += int(line.split()[1]) * 1024
        return {"memory_own_bytes": own, "memory_shared_bytes": mapped - own}

    def discard(self, branch_id, confirmation):
        """Stop and erase a branch. Original guests are never erased."""
        if confirmation != "DISCARD:" + str(branch_id):
            raise TimelineError(f"Discard confirmation must exactly match DISCARD:{branch_id}")
        manager = self.fleet.get(branch_id)
        if self._branch_info(branch_id) is None:
            raise TimelineError("Only branches can be discarded")
        with self._fleet_lock():
            manager._locked_call(self._quit, manager)
            if manager.status()["status"] != "stopped":
                raise TimelineError("The branch did not stop")
            shutil.rmtree(self.fleet.root / branch_id)
        return {"discarded": branch_id}

    def erase(self, vm_id, confirmation):
        """Erase a stopped guest with its disk and its backups. Checkpoints made from it stay, and can bring it back."""
        if confirmation != "ERASE:" + str(vm_id):
            raise TimelineError(f"Erase confirmation must exactly match ERASE:{vm_id}")
        if vm_id == "default":
            raise TimelineError("The default guest cannot be erased")
        manager = self.fleet.get(vm_id)
        with self._fleet_lock():
            if manager.status()["status"] != "stopped":
                raise TimelineError("Stop the guest first")
            shutil.rmtree(self.fleet.root / vm_id)
        return {"erased": vm_id}

    # --- rewind and promote -------------------------------------------------

    def rewind(self, vm_id, name, confirmation):
        """Return a running guest to a checkpoint, first checkpointing its present state."""
        if confirmation != "REWIND:" + str(name):
            raise TimelineError(f"Rewind confirmation must exactly match REWIND:{name}")
        return self._replace(vm_id, self._load(name))

    def heal(self, vm_id, name, kept):
        """Return a broken guest to a checkpoint. Its broken state is kept if it can still be read."""
        manifest, manager = self._load(name), self.fleet.get(vm_id)
        try:
            self.checkpoint(vm_id, kept, resume=False)
        except (VMError, OSError):
            pass  # healing matters more than the evidence
        with self._fleet_lock():
            manager._locked_call(self._swap, manager, manifest, kept)
        return {"id": vm_id, "resumed_from": name}

    @staticmethod
    def qemu_version(binary):
        try:
            text = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            text = ""
        found = re.search(r"version (\d+\.\d+)", text)
        return found[1] if found else None

    def when_broken(self, vm_id, command, timeout, poll=lambda: None, prefix="b-"):
        """Search a guest's checkpoints for the first one in which ``command`` fails."""
        command = self._argv(command, "command")
        moments = sorted(
            (self._load(name, verify=False) for name in self._names()), key=lambda item: item["created_at"]
        )
        names = [item["name"] for item in moments if item["source"] == vm_id and item["agent"]]
        if len(names) < 2:
            raise TimelineError("this guest needs at least two checkpoints to search")
        tried = {}

        def works(index):
            if index not in tried:
                branch = f"{prefix}{index}"
                if self.is_branch(branch):  # left by an attempt that was interrupted
                    self.discard(branch, "DISCARD:" + branch)
                self.fork(names[index], branch, isolated=True)
                try:
                    tried[index] = self.run_in_branch(branch, command, timeout, poll)["exit_code"] == 0
                finally:
                    self.discard(branch, "DISCARD:" + branch)
            return tried[index]

        good, bad = 0, len(names) - 1
        if not works(good):
            raise TimelineError(f"the command already fails in the oldest checkpoint, {names[good]}")
        if works(bad):
            raise TimelineError(f"the command still works in the newest checkpoint, {names[bad]}")
        while bad - good > 1:
            middle = (good + bad) // 2
            good, bad = (middle, bad) if works(middle) else (good, middle)
        return {
            "last_working": names[good],
            "first_broken": names[bad],
            "tried": {names[index]: answer for index, answer in sorted(tried.items())},
        }

    def _replace(self, vm_id, manifest):
        manager = self.fleet.get(vm_id)
        undo = f"undo-{vm_id}-{time.time_ns() // 1_000_000}"
        self.checkpoint(vm_id, undo)
        started = time.monotonic()
        with self._fleet_lock():
            manager._locked_call(self._swap, manager, manifest, undo)
        return {
            "id": vm_id,
            "resumed_from": manifest["name"],
            "undo_checkpoint": undo,
            "switch_ms": round((time.monotonic() - started) * 1000),
        }

    def _swap(self, manager, manifest, undo):
        state = manager._read()
        if state["memory_mib"] != manifest["memory_mib"] or state["cpus"] != manifest["cpus"]:
            raise TimelineError("The checkpoint has different memory or CPU settings from this guest")
        disk = Path(state["disk"])
        forwards = manager._network_args()[0][1]
        previous = disk.with_name("." + disk.name + ".previous")
        self._quit(manager)
        os.replace(disk, previous)
        try:
            self._resume_into(manager, manifest, disk, forwards)
        except Exception as error:
            os.replace(previous, disk)
            raise TimelineError(
                f"The guest is stopped with its disk unchanged; its running state is in checkpoint {undo}: {error}"
            ) from error
        previous.unlink()

    def promote(self, branch_id, confirmation):
        """Move a branch's live state into the guest it was forked from, without a reboot."""
        if confirmation != "PROMOTE:" + str(branch_id):
            raise TimelineError(f"Promote confirmation must exactly match PROMOTE:{branch_id}")
        self.fleet.get(branch_id)
        info = self._branch_info(branch_id)
        if info is None:
            raise TimelineError("Only branches can be promoted")
        name = f"promoted-{branch_id}-{time.time_ns() // 1_000_000}"[:48]
        self.checkpoint(branch_id, name)
        return {"promoted": branch_id, **self._replace(info["source"], self._load(name))}

    # --- trials -------------------------------------------------------------

    def run_in_branch(self, vm_id, argv, timeout, poll=lambda: None, keep=MAX_OUTPUT):
        """Run a command in a branch, never in an original guest. ``poll`` may raise to stop waiting."""
        if self._branch_info(vm_id) is None:
            raise TimelineError("Commands run only in branches, never in an original guest")
        return self.run_in_guest(vm_id, argv, timeout, poll, keep)

    def run_in_guest(self, vm_id, argv, timeout, poll=lambda: None, keep=MAX_OUTPUT):
        """Run a command in any running guest. Only for what the operator asked for."""
        result = self._command(vm_id, AS_SERVICE + argv, timeout, poll, keep)
        if result["exit_code"] and result["output"].startswith(NOT_STARTED):
            # SELinux systems do not let services pass their output on. There the agent is an ordinary service itself.
            result = self._command(vm_id, argv, timeout, poll, keep)
        return result

    def _command(self, vm_id, argv, timeout, poll, keep):
        client = GuestAgentClient(self.fleet.get(vm_id).agent_dir / "agent.sock", timeout=60)
        started = time.monotonic()
        try:
            pid = self._spawn(client, argv)
        except GuestAgentError as error:
            if "disabled" in str(error) or "not allowed" in str(error):
                raise TimelineError(REFUSED) from None
            if "No such file" not in str(error) or argv[: len(AS_SERVICE)] != AS_SERVICE:
                raise
            pid = self._spawn(client, argv[len(AS_SERVICE) :])  # a guest without systemd
        while True:
            poll()
            status = client.exchange("guest-exec-status", {"pid": pid})
            elapsed = time.monotonic() - started
            if status["exited"]:
                break
            if elapsed > timeout:
                return {"exit_code": None, "timed_out": True, "duration_s": round(elapsed, 2), "output": ""}
            time.sleep(0.1)
        output = b"".join(base64.b64decode(status.get(key, "")) for key in ("out-data", "err-data"))
        return {
            "exit_code": status.get("exitcode"),
            "timed_out": False,
            "duration_s": round(elapsed, 2),
            "output": output[-keep:].decode("utf-8", errors="replace"),
        }

    @staticmethod
    def _spawn(client, argv):
        return client.exchange("guest-exec", {"path": argv[0], "arg": argv[1:], "capture-output": True})["pid"]

    @staticmethod
    def _argv(value, label):
        if (
            not isinstance(value, list)
            or not 1 <= len(value) <= 32
            or not all(isinstance(part, str) and 0 < len(part) <= 2048 and "\0" not in part for part in value)
        ):
            raise TimelineError(f"{label} must be a list of 1 to 32 non-empty strings")
        return value

    def start_trial(self, vm_id, candidates, check=None, timeout=120):
        """Validate a trial and run it in the background; read the outcome from ``overview``."""
        if not isinstance(candidates, dict) or not 1 <= len(candidates) <= MAX_CANDIDATES:
            raise TimelineError(f"candidates must map 1 to {MAX_CANDIDATES} branch names to commands")
        for branch_id, command in candidates.items():
            self.fleet.validate_id(branch_id)
            self._argv(command, f"candidate {branch_id}")
            if branch_id == "default" or (self.fleet.root / branch_id).exists():
                raise VMFleetError("VM instance already exists: " + branch_id)
        if check is not None:
            self._argv(check, "check")
        if type(timeout) is not int or not 1 <= timeout <= 3600:
            raise TimelineError("timeout_s must be an integer from 1 to 3600")
        if self.fleet.get(vm_id).status()["status"] != "running":
            raise TimelineError("Only a running guest can be tried")
        if not self._trial_lock.acquire(blocking=False):
            raise TimelineError("Another trial is running")
        trial = {
            "id": f"trial-{time.time_ns() // 1_000_000}",
            "source": vm_id,
            "status": "running",
            "started_at": time.time(),
            "candidates": candidates,
            "check": check,
            "timeout_s": timeout,
        }
        try:
            self._record(trial)
            thread = threading.Thread(target=self._run_trial, args=(trial,), name=trial["id"], daemon=True)
            thread.start()
        except BaseException:
            self._trial_lock.release()
            raise
        return dict(trial)

    def _run_trial(self, trial):
        forked = []
        try:
            name = trial["id"]
            trial["pause_ms"] = self.checkpoint(trial["source"], name)["pause_ms"]
            trial["checkpoint"] = name
            for branch_id in trial["candidates"]:
                self.fork(name, branch_id)
                forked.append(branch_id)
            with ThreadPoolExecutor(len(trial["candidates"])) as pool:
                results = list(pool.map(lambda item: self._try(trial, *item), trial["candidates"].items()))
            trial["results"] = rank(results)
            trial["winner"] = trial["results"][0]["id"] if trial["results"][0]["passed"] else None
            trial["status"] = "completed"
        except Exception as error:
            trial.update(status="failed", error=str(error))
            for branch_id in forked:
                self.discard(branch_id, "DISCARD:" + branch_id)
        finally:
            trial["finished_at"] = time.time()
            try:
                self._record(trial)
            finally:
                self._trial_lock.release()

    def _try(self, trial, branch_id, command):
        result = {"id": branch_id, "passed": False}
        try:
            result.update(self.run_in_branch(branch_id, command, trial["timeout_s"]))
            result["passed"] = result["exit_code"] == 0
            if trial["check"] and not result["timed_out"]:
                result["check"] = self.run_in_branch(branch_id, trial["check"], trial["timeout_s"])
                result["passed"] = result["check"]["exit_code"] == 0
            result["usage"] = self.usage(branch_id)
        except (VMError, GuestAgentError) as error:
            result.update(passed=False, error=str(error))
        return result

    def _trials(self):
        try:
            return json.loads(self.trial_file.read_text())
        except FileNotFoundError:
            return []

    def _record(self, trial):
        others = [item for item in self._trials() if item["id"] != trial["id"]]
        _write_json(self.trial_file, [*others, trial][-20:])

    def _finish_swaps(self):
        """Put right a promote or rewind that the control plane did not live to finish. spec/Replace.tla checks this."""
        managers = [self.fleet.default_manager]
        managers += [self.fleet.get(item["id"]) for item in self.fleet.list_instances()["instances"][1:]
                     if item["status"] != "unavailable"]  # fmt: skip
        for folder in {path for item in managers for path in (item.vm_dir, item.disk.parent)}:
            for previous in folder.glob(".*.previous") if folder.is_dir() else ():
                disk = previous.with_name(previous.name[1 : -len(".previous")])
                if disk.exists():
                    previous.unlink()  # the new disk was complete before it got its name
                else:
                    os.replace(previous, disk)

    def recover(self):
        """Finish interrupted swaps, and mark interrupted trials; their branches stay available."""
        self._finish_swaps()
        trials = self._trials()
        for trial in trials:
            if trial["status"] == "running":
                trial.update(status="interrupted", error="the control plane restarted during this trial")
        if trials:
            _write_json(self.trial_file, trials)

    def overview(self):
        checkpoints = []
        for name in self._names():
            try:
                checkpoints.append(self._describe(self._load(name, verify=False)))
            except VMError as error:
                checkpoints.append({"name": name, "error": str(error)})
        branches = [
            self.usage(item["id"])
            for item in self.fleet.list_instances()["instances"]
            if item["status"] != "unavailable" and self._branch_info(item["id"])
        ]
        return {"checkpoints": checkpoints, "branches": branches, "trials": self._trials()[::-1]}
