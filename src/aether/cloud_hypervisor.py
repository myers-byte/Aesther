"""Managed Cloud Hypervisor adapter with verified process ownership.

This adapter deliberately exposes only create/start/status/stop. Networking,
interactive consoles, snapshots and migration are not advertised until their
own acceptance suites exist.
"""

import fcntl
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path


class CloudHypervisorError(RuntimeError):
    pass


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path, timeout=2.0):
        super().__init__("localhost", timeout=timeout)
        self.socket_path = str(socket_path)

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.socket_path)
        self.sock = sock


class CloudHypervisorManager:
    """Own one local Cloud Hypervisor instance; never adopts external VMMs."""

    def __init__(self, root, binary=None, kernel=None, rootfs=None, startup_timeout=10.0, shutdown_timeout=10.0):
        requested_root = Path(root).expanduser()
        if requested_root.is_symlink():
            raise CloudHypervisorError("Cloud Hypervisor state directory must not be a symlink")
        self.root = requested_root.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root.chmod(0o700)
        self.socket_path = self.root / "api.sock"
        self.state_path = self.root / "state.json"
        self.log_path = self.root / "cloud-hypervisor.log"
        self.lock_path = self.root / "lifecycle.lock"
        self.binary = binary or shutil.which("cloud-hypervisor")
        self.kernel = Path(kernel or os.environ.get("AETHER_CH_KERNEL", "")).expanduser()
        self.rootfs = Path(rootfs or os.environ.get("AETHER_CH_ROOTFS", "")).expanduser()
        self.startup_timeout = float(startup_timeout)
        self.shutdown_timeout = float(shutdown_timeout)
        if self.startup_timeout <= 0 or self.shutdown_timeout <= 0:
            raise CloudHypervisorError("timeouts must be positive")
        if len(os.fsencode(self.socket_path)) >= 100:
            raise CloudHypervisorError("Cloud Hypervisor API socket path exceeds Unix socket limit")

    def _lock(self):
        stream = self.lock_path.open("a+")
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        return stream

    @staticmethod
    def _proc_start_ticks(pid):
        try:
            raw = Path(f"/proc/{int(pid)}/stat").read_text()
            tail = raw[raw.rfind(")") + 2 :].split()
            return int(tail[19])
        except (OSError, ValueError, IndexError, TypeError):
            return None

    def _read_state(self):
        try:
            data = json.loads(self.state_path.read_text())
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError):
            raise CloudHypervisorError("persisted Cloud Hypervisor state is unreadable") from None

    def _write_state(self, data):
        fd, name = tempfile.mkstemp(prefix=".state-", dir=str(self.root))
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(data, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(name, 0o600)
            os.replace(name, self.state_path)
        finally:
            try:
                os.unlink(name)
            except FileNotFoundError:
                pass

    def _identity(self, state):
        pid, ticks = state.get("pid"), state.get("proc_start_ticks")
        if type(pid) is not int or type(ticks) is not int:
            return False
        if self._proc_start_ticks(pid) != ticks:
            return False
        try:
            command = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            return False
        return b"cloud-hypervisor" in command and os.fsencode(str(self.socket_path)) in command

    def _request(self, method, endpoint, payload=None):
        connection = _UnixHTTPConnection(self.socket_path, timeout=3.0)
        body = None if payload is None else json.dumps(payload).encode()
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, "/api/v1" + endpoint, body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read(1024 * 1024)
            if response.status < 200 or response.status >= 300:
                raise CloudHypervisorError(
                    "Cloud Hypervisor API {} returned HTTP {}: {}".format(
                        endpoint, response.status, raw[:512].decode("utf-8", "replace")
                    )
                )
            if not raw:
                return {}
            try:
                value = json.loads(raw)
            except json.JSONDecodeError:
                return {"raw": raw[:512].decode("utf-8", "replace")}
            return value if isinstance(value, dict) else {"value": value}
        except (OSError, http.client.HTTPException) as error:
            raise CloudHypervisorError("Cloud Hypervisor API unavailable: " + str(error)) from error
        finally:
            connection.close()

    def preflight(self):
        binary_ok = bool(self.binary and Path(self.binary).is_file() and os.access(self.binary, os.X_OK))
        kvm = Path("/dev/kvm")
        kvm_ok = kvm.is_char_device() and os.access(kvm, os.R_OK | os.W_OK)
        kernel_ok = bool(
            str(self.kernel)
            and self.kernel.is_absolute()
            and not self.kernel.is_symlink()
            and self.kernel.is_file()
            and os.access(self.kernel, os.R_OK)
        )
        rootfs_ok = bool(
            str(self.rootfs)
            and self.rootfs.is_absolute()
            and not self.rootfs.is_symlink()
            and self.rootfs.is_file()
            and os.access(self.rootfs, os.R_OK)
        )
        checks = {"binary": binary_ok, "kvm": kvm_ok, "kernel": kernel_ok, "rootfs": rootfs_ok}
        return {
            "backend": "cloud-hypervisor",
            "ready": all(checks.values()),
            "checks": checks,
            "reason": None
            if all(checks.values())
            else "Cloud Hypervisor requires executable, accessible KVM, kernel image and raw rootfs",
        }

    def _validate_inputs(self, memory_mib, cpus):
        if type(memory_mib) is not int or not 512 <= memory_mib <= 65536:
            raise CloudHypervisorError("memory_mib must be an integer from 512 to 65536")
        if type(cpus) is not int or not 1 <= cpus <= 64:
            raise CloudHypervisorError("cpus must be an integer from 1 to 64")
        if not self.binary or not Path(self.binary).is_file() or not os.access(self.binary, os.X_OK):
            raise CloudHypervisorError("cloud-hypervisor executable is not installed or executable")
        kvm = Path("/dev/kvm")
        if not kvm.is_char_device() or not os.access(kvm, os.R_OK | os.W_OK):
            raise CloudHypervisorError("Cloud Hypervisor requires accessible /dev/kvm")
        for label, path in (("kernel", self.kernel), ("rootfs", self.rootfs)):
            if not str(path) or not path.is_absolute() or path.is_symlink() or not path.is_file():
                raise CloudHypervisorError(
                    f"configured Cloud Hypervisor {label} must be an absolute regular file, not a symlink"
                )
            if not os.access(path, os.R_OK):
                raise CloudHypervisorError(f"configured Cloud Hypervisor {label} is not readable")

    def _wait_api(self, process):
        deadline = time.monotonic() + self.startup_timeout
        last_error = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise CloudHypervisorError(f"Cloud Hypervisor exited during startup with code {process.returncode}")
            try:
                self._request("GET", "/vmm.ping")
                return
            except CloudHypervisorError as error:
                last_error = error
                time.sleep(0.05)
        raise CloudHypervisorError("Cloud Hypervisor API did not become ready: " + str(last_error))

    def start(self, memory_mib=2048, cpus=2):
        lock = self._lock()
        try:
            current = self._read_state()
            if current:
                if self._identity(current):
                    raise CloudHypervisorError(
                        "Cloud Hypervisor process is already active; reconcile before another start"
                    )
                if self._proc_start_ticks(current.get("pid")) is None:
                    current.update(
                        status="stopped", pid=None, proc_start_ticks=None, reconciliation="verified_process_absent"
                    )
                    self._write_state(current)
                    self.socket_path.unlink(missing_ok=True)
                else:
                    raise CloudHypervisorError("Cloud Hypervisor state is ambiguous; refusing to launch a second VMM")
            self._validate_inputs(memory_mib, cpus)
            self.socket_path.unlink(missing_ok=True)
            command = [str(self.binary), "--api-socket", f"path={self.socket_path}"]
            log = self.log_path.open("ab", buffering=0)
            process = None
            try:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                    start_new_session=True,
                )
                self._wait_api(process)
                config = {
                    "cpus": {"boot_vcpus": cpus, "max_vcpus": cpus},
                    "memory": {"size": memory_mib * 1024 * 1024},
                    "payload": {
                        "kernel": str(self.kernel),
                        "cmdline": os.environ.get("AETHER_CH_KERNEL_CMDLINE", "console=ttyS0 root=/dev/vda rw"),
                    },
                    "disks": [{"path": str(self.rootfs), "image_type": "Raw"}],
                    "rng": {"src": "/dev/urandom"},
                }
                self._request("PUT", "/vm.create", config)
                self._request("PUT", "/vm.boot")
                ticks = self._proc_start_ticks(process.pid)
                if ticks is None:
                    raise CloudHypervisorError("could not verify Cloud Hypervisor process identity")
                state = {
                    "schema": "aether.cloud-hypervisor.state.v1",
                    "status": "running",
                    "pid": process.pid,
                    "proc_start_ticks": ticks,
                    "memory_mib": memory_mib,
                    "cpus": cpus,
                    "kernel": str(self.kernel),
                    "rootfs": str(self.rootfs),
                    "started_at": time.time(),
                }
                self._write_state(state)
                return self.status()
            except Exception:
                if process is not None and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)
                self.socket_path.unlink(missing_ok=True)
                raise
            finally:
                log.close()
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            lock.close()

    def status(self):
        state = self._read_state()
        if not state:
            return {"backend": "cloud-hypervisor", "status": "stopped", "managed": True}
        if state.get("status") not in ("running", "paused"):
            return dict(state, backend="cloud-hypervisor", managed=True)
        if not self._identity(state):
            return {
                "backend": "cloud-hypervisor",
                "status": "unknown",
                "managed": True,
                "reason": "recorded process identity could not be verified",
            }
        try:
            info = self._request("GET", "/vm.info")
            reported = str(info.get("state", "")).lower()
            status = {
                "running": "running",
                "paused": "paused",
                "shutdown": "stopped",
                "created": "created",
                "breakpoint": "unknown",
            }.get(reported, "unknown")
            return dict(
                state, status=status, backend="cloud-hypervisor", managed=True, vmm_process_active=True, api_info=info
            )
        except CloudHypervisorError as error:
            return {"backend": "cloud-hypervisor", "status": "unknown", "managed": True, "reason": str(error)}

    def pause(self):
        lock = self._lock()
        try:
            state = self._read_state()
            if not self._identity(state):
                raise CloudHypervisorError("refusing pause because process identity is not verified")
            self._request("PUT", "/vm.pause")
            state.update(status="paused", paused_at=time.time())
            self._write_state(state)
            return self.status()
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            lock.close()

    def resume(self):
        lock = self._lock()
        try:
            state = self._read_state()
            if not self._identity(state):
                raise CloudHypervisorError("refusing resume because process identity is not verified")
            self._request("PUT", "/vm.resume")
            state.update(status="running", resumed_at=time.time())
            self._write_state(state)
            return self.status()
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            lock.close()

    def stop(self):
        lock = self._lock()
        try:
            state = self._read_state()
            if not state:
                return {"backend": "cloud-hypervisor", "status": "stopped", "already_stopped": True}
            if not self._identity(state):
                if self._proc_start_ticks(state.get("pid")) is None:
                    state.update(
                        status="stopped",
                        pid=None,
                        proc_start_ticks=None,
                        stopped_at=time.time(),
                        reconciliation="verified_process_absent",
                    )
                    self._write_state(state)
                    self.socket_path.unlink(missing_ok=True)
                    return dict(state, backend="cloud-hypervisor")
                state.update(status="unknown", reconciliation="process_identity_mismatch")
                self._write_state(state)
                raise CloudHypervisorError("refusing to signal a process whose identity cannot be verified")
            pid = state["pid"]
            try:
                self._request("PUT", "/vm.shutdown")
            except CloudHypervisorError:
                # The VMM may already have shut down the guest; process identity
                # remains the authority for the fallback shutdown sequence.
                pass
            try:
                self._request("PUT", "/vmm.shutdown")
            except CloudHypervisorError:
                pass
            deadline = time.monotonic() + self.shutdown_timeout
            while time.monotonic() < deadline and self._proc_start_ticks(pid) == state["proc_start_ticks"]:
                time.sleep(0.05)
            if self._proc_start_ticks(pid) == state["proc_start_ticks"]:
                if not self._identity(state):
                    raise CloudHypervisorError("Cloud Hypervisor identity changed during shutdown")
                os.kill(pid, signal.SIGTERM)
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and self._proc_start_ticks(pid) == state["proc_start_ticks"]:
                    time.sleep(0.05)
            if self._proc_start_ticks(pid) == state["proc_start_ticks"]:
                if not self._identity(state):
                    raise CloudHypervisorError("Cloud Hypervisor identity changed before SIGKILL")
                os.kill(pid, signal.SIGKILL)
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and self._proc_start_ticks(pid) == state["proc_start_ticks"]:
                    time.sleep(0.05)
            if self._proc_start_ticks(pid) == state["proc_start_ticks"]:
                state.update(status="unknown", reconciliation="process_survived_shutdown")
                self._write_state(state)
                raise CloudHypervisorError("Cloud Hypervisor process did not exit after verified shutdown")
            state.update(
                status="stopped",
                pid=None,
                proc_start_ticks=None,
                stopped_at=time.time(),
                reconciliation="verified_process_absent",
            )
            self._write_state(state)
            self.socket_path.unlink(missing_ok=True)
            return dict(state, backend="cloud-hypervisor")
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            lock.close()

    def reconcile(self):
        state = self._read_state()
        if not state:
            return {"backend": "cloud-hypervisor", "status": "stopped", "action": "no_state"}
        if state.get("status") in ("running", "paused") and self._identity(state):
            observed = self.status()
            if observed.get("status") in ("running", "paused"):
                return dict(observed, action="verified")
            return dict(observed, action="retained_fail_closed")
        if self._proc_start_ticks(state.get("pid")) is None:
            state.update(status="stopped", pid=None, proc_start_ticks=None, reconciliation="verified_process_absent")
            self._write_state(state)
            self.socket_path.unlink(missing_ok=True)
            return dict(state, backend="cloud-hypervisor", action="verified_stopped")
        state.update(status="unknown", reconciliation="identity_mismatch")
        self._write_state(state)
        return dict(state, backend="cloud-hypervisor", action="retained_fail_closed")
