"""Managed Firecracker microVMs: start, pause, snapshot, restore, stop and recovery.

Firecracker needs KVM. Its process is identified by PID and start time, so a reused PID
is never signalled, and the guest keeps running if the control plane restarts.
"""

import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from .cloud_hypervisor import _UnixHTTPConnection

BOOT = "console=ttyS0 reboot=k panic=1 root=/dev/vda rw"


class FirecrackerError(RuntimeError):
    status = 409


class FirecrackerManager:
    def __init__(self, root, binary=None, kernel=None, rootfs=None):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.binary = binary or os.environ.get("AETHER_FIRECRACKER_BINARY") or shutil.which("firecracker")
        self.kernel = Path(kernel or os.environ.get("AETHER_FIRECRACKER_KERNEL", "/nonexistent"))
        self.rootfs = Path(rootfs or os.environ.get("AETHER_FIRECRACKER_ROOTFS", "/nonexistent"))
        self.state_file, self.socket = self.root / "state.json", self.root / "api.sock"
        self.disk, self.log = self.root / "disk.ext4", self.root / "console.log"
        if len(str(self.socket)) > 100:
            raise FirecrackerError("the Firecracker folder path is too long for a socket")

    @contextmanager
    def _lock(self):
        with (self.root / ".lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    # --- process identity ---------------------------------------------------

    @staticmethod
    def _started(pid):
        try:
            return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        except (OSError, IndexError, ValueError):
            return None

    def _state(self):
        try:
            state = json.loads(self.state_file.read_text())
        except FileNotFoundError:
            return {"status": "stopped"}
        if state["status"] != "stopped":
            started = self._started(state["pid"])
            zombie = started is not None and Path(f"/proc/{state['pid']}/stat").read_text().rsplit(")", 1)[1][1] == "Z"
            if started != state["started"] or zombie:
                state = {**state, "status": "stopped", "pid": None, "reason": "the microVM has exited"}
                self._save(state)
        return state

    def _save(self, state):
        partial = self.state_file.with_suffix(".tmp")
        partial.write_text(json.dumps(state, indent=2) + "\n")
        os.replace(partial, self.state_file)
        return state

    # --- API ----------------------------------------------------------------

    def _request(self, method, path, body=None, timeout=30):
        connection = _UnixHTTPConnection(str(self.socket), timeout=timeout)
        try:
            payload = None if body is None else json.dumps(body)
            connection.request(
                method, path, payload, {"Content-Type": "application/json", "Accept": "application/json"}
            )
            response = connection.getresponse()
            text = response.read().decode()
        except OSError as error:
            raise FirecrackerError(f"Firecracker did not answer: {error}") from error
        finally:
            connection.close()
        if response.status >= 300:
            raise FirecrackerError(f"Firecracker refused {path}: {text[:300]}")
        return json.loads(text) if text else {}

    def preflight(self):
        kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
        checks = {
            "binary": bool(self.binary and Path(self.binary).is_file()),
            "kvm": kvm,
            "kernel": self.kernel.is_file(),
            "rootfs": self.rootfs.is_file(),
        }
        return {"available": all(checks.values()), "checks": checks, "missing": [k for k, v in checks.items() if not v]}

    def _launch(self):
        self.socket.unlink(missing_ok=True)
        with self.log.open("ab") as log:
            process = subprocess.Popen(
                [self.binary, "--api-sock", str(self.socket), "--id", "aether"],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        for _ in range(250):
            if self.socket.exists():
                return process, self._started(process.pid)
            if process.poll() is not None:
                break
            time.sleep(0.02)
        process.kill()
        raise FirecrackerError(f"Firecracker did not start; see {self.log}")

    def _run(self, configure, record):
        process, started = self._launch()
        try:
            begun = time.monotonic()
            configure()
            record["ready_ms"] = round((time.monotonic() - begun) * 1000)
            return self._save({**record, "status": "running", "pid": process.pid, "started": started})
        except BaseException:
            process.kill()
            process.wait()
            raise

    # --- lifecycle ----------------------------------------------------------

    def start(self, memory_mib=512, cpus=1):
        if type(memory_mib) is not int or not 128 <= memory_mib <= 32768:
            raise FirecrackerError("memory_mib must be from 128 to 32768")
        if type(cpus) is not int or not 1 <= cpus <= 32:
            raise FirecrackerError("cpus must be from 1 to 32")
        with self._lock():
            if self._state()["status"] != "stopped":
                raise FirecrackerError("the microVM is already running")
            missing = self.preflight()["missing"]
            if missing:
                raise FirecrackerError("Firecracker is missing: " + ", ".join(missing))
            if not self.disk.exists():
                partial = self.disk.with_suffix(".partial")
                subprocess.run(
                    ["cp", "--reflink=auto", "--sparse=always", str(self.rootfs), str(partial)], check=True, timeout=600
                )
                os.replace(partial, self.disk)

            def configure():
                self._request(
                    "PUT",
                    "/machine-config",
                    {"vcpu_count": cpus, "mem_size_mib": memory_mib, "track_dirty_pages": True},
                )
                self._request("PUT", "/boot-source", {"kernel_image_path": str(self.kernel), "boot_args": BOOT})
                disk = {"drive_id": "rootfs", "path_on_host": str(self.disk), "is_root_device": True}
                self._request("PUT", "/drives/rootfs", {**disk, "is_read_only": False})
                self._request("PUT", "/entropy", {})
                self._request("PUT", "/actions", {"action_type": "InstanceStart"})

            return self._run(configure, {"memory_mib": memory_mib, "cpus": cpus, "started_at": time.time()})

    def _change(self, expected, target):
        with self._lock():
            state = self._state()
            if state["status"] != expected:
                raise FirecrackerError(f"the microVM is {state['status']}, not {expected}")
            self._request("PATCH", "/vm", {"state": "Paused" if target == "paused" else "Resumed"})
            return self._save({**state, "status": target})

    def pause(self):
        return self._change("running", "paused")

    def resume(self):
        return self._change("paused", "running")

    def _snapshot(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name):
            raise FirecrackerError("a snapshot name is lowercase letters, digits or hyphens")
        return self.root / "snapshots" / name

    def snapshot(self, name):
        """Save memory, devices and disk together. The guest pauses only while they are written."""
        folder = self._snapshot(name)
        with self._lock():
            state = self._state()
            if state["status"] not in ("running", "paused"):
                raise FirecrackerError("the microVM is not running")
            if folder.exists():
                raise FirecrackerError("that snapshot already exists")
            partial = folder.with_name("." + name)
            shutil.rmtree(partial, ignore_errors=True)
            partial.mkdir(mode=0o700, parents=True)
            begun = time.monotonic()
            if state["status"] == "running":
                self._request("PATCH", "/vm", {"state": "Paused"})
            try:
                files = {"snapshot_path": str(partial / "vm.state"), "mem_file_path": str(partial / "memory")}
                self._request("PUT", "/snapshot/create", {"snapshot_type": "Full", **files}, timeout=300)
                copy = ["cp", "--reflink=auto", "--sparse=always", str(self.disk), str(partial / "disk.ext4")]
                subprocess.run(copy, check=True, timeout=600)
            finally:
                if state["status"] == "running":
                    self._request("PATCH", "/vm", {"state": "Resumed"})
            details = {"memory_mib": state["memory_mib"], "cpus": state["cpus"], "created_at": time.time()}
            (partial / "details.json").write_text(json.dumps(details))
            os.replace(partial, folder)
            return {"name": name, "pause_ms": round((time.monotonic() - begun) * 1000)}

    def restore(self, name, confirmation):
        """Return the stopped microVM to a snapshot, running, exactly where it was."""
        folder = self._snapshot(name)
        if confirmation != f"RESTORE:{name}":
            raise FirecrackerError(f"confirmation must be RESTORE:{name}")
        with self._lock():
            if self._state()["status"] != "stopped":
                raise FirecrackerError("stop the microVM first")
            if not (folder / "details.json").is_file():
                raise FirecrackerError("that snapshot does not exist")
            partial = self.disk.with_suffix(".partial")
            copy = ["cp", "--reflink=auto", "--sparse=always", str(folder / "disk.ext4"), str(partial)]
            subprocess.run(copy, check=True, timeout=600)
            os.replace(partial, self.disk)
            memory = {"backend_type": "File", "backend_path": str(folder / "memory")}
            body = {"snapshot_path": str(folder / "vm.state"), "mem_backend": memory, "resume_vm": True}
            details = json.loads((folder / "details.json").read_text())
            return self._run(lambda: self._request("PUT", "/snapshot/load", body), {**details, "restored_from": name})

    def stop(self, grace=10):
        """Ask the guest to shut down, then end its verified process."""
        with self._lock():
            state = self._state()
            if state["status"] == "stopped":
                return state
            if state["status"] == "running":
                try:
                    self._request("PUT", "/actions", {"action_type": "SendCtrlAltDel"})
                except FirecrackerError:
                    grace = 0  # Arm guests have no keyboard
            else:
                grace = 0
            for step in (None, signal.SIGTERM, signal.SIGKILL):
                if step and self._started(state["pid"]) == state["started"]:
                    os.kill(state["pid"], step)
                deadline = time.monotonic() + (grace if step is None else 5)
                while time.monotonic() < deadline:
                    try:
                        os.waitpid(state["pid"], os.WNOHANG)
                    except (ChildProcessError, OSError):
                        pass
                    if self._state()["status"] == "stopped":
                        return self._state()
                    time.sleep(0.05)
            raise FirecrackerError("the microVM process did not exit")

    def status(self):
        state = self._state()
        snapshots = sorted(path.parent.name for path in (self.root / "snapshots").glob("[a-z]*/details.json"))
        return {**state, "snapshots": snapshots, "preflight": self.preflight()}

    def console(self, size=16384):
        try:
            return {"log": self.log.read_bytes()[-size:].decode("utf-8", errors="replace")}
        except FileNotFoundError:
            return {"log": ""}
