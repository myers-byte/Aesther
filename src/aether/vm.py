"""Local QEMU lifecycle manager with disk-guest and Buildroot AetherOS boot modes."""

import fcntl
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from . import seedimage
from .config import DATA_DIR, DEFAULT_DISK, ROOT, VM_DIR
from .guest_agent import GuestAgentClient, GuestAgentError
from .guest_arch import PROFILES, firmware_folder, guest_arch
from .guest_features import FeatureError, GuestFeatures

MAX_SOCKET_PATH = 100


class VMError(RuntimeError):
    pass


def plain_console(argv):
    """Undo ``_with_console`` in a running guest's command line."""
    argv = list(argv)
    for at, item in enumerate(argv):
        if item == "-chardev" and argv[at + 1].startswith("socket,id=console0,"):
            log = argv[at + 1].partition("logfile=")[2].removesuffix(",logappend=off")
            argv[argv.index("chardev:console0")] = f"file:{log}"
            return argv[:at] + argv[at + 2 :]
    return argv


class VMManager:
    def __init__(self, vm_dir=VM_DIR, disk=DEFAULT_DISK, network_forwards_env="AETHER_VM_HOSTFWD", name="default"):
        self.name = name  # what people call it; its own files are always called "default"
        self.vm_dir, self.disk = Path(vm_dir), Path(disk)
        self.network_forwards_env = network_forwards_env
        self.vm_dir.mkdir(parents=True, exist_ok=True)
        self.agent_dir, self.qmp_path = self.vm_dir / "guest-agent", self.vm_dir / "default.qmp"
        if len(os.fsencode(self.agent_dir / "agent.sock")) > MAX_SOCKET_PATH:
            # Linux limits socket paths to 107 bytes, and Termux's own folders use half of that.
            private = Path(tempfile.gettempdir()) / f"aether-{os.getuid()}"
            self._private_dir(private)
            name = hashlib.sha256(os.fsencode(self.vm_dir.resolve())).hexdigest()[:16]
            self.agent_dir, self.qmp_path = private / name, private / name / "qmp"
        self._private_dir(self.agent_dir)

    @staticmethod
    def _private_dir(path):
        if path.is_symlink():
            raise VMError("Guest-agent directory must not be a symbolic link")
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.stat().st_uid != os.getuid():
            raise VMError("Guest-agent directory belongs to another user")
        try:
            path.chmod(0o700)
        except OSError:
            pass

    def _locked_call(self, callback, *args, **kwargs):
        """Serialize per-VM lifecycle and offline disk mutations across API threads."""
        lock_path = self.vm_dir / "default.lifecycle.lock"
        with lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                return callback(*args, **kwargs)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _paths(self, vm_id):
        if vm_id != "default":
            raise VMError("Only the configured default VM is enabled")
        return self.vm_dir / "default.json", self.vm_dir / "default.log"

    def _write(self, state):
        path, _ = self._paths("default")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2) + "\n")
        os.replace(tmp, path)

    def _proc_info(self, pid):
        proc_path = Path(f"/proc/{pid}")
        try:
            raw = (proc_path / "stat").read_text()
            fields = raw[raw.rfind(")") + 2 :].split()
            return fields[19], fields[0]
        except FileNotFoundError:
            return None, "MISSING"
        except PermissionError:
            return None, "UNKNOWN"
        except (OSError, IndexError):
            return (None, "UNKNOWN") if proc_path.exists() else (None, "MISSING")

    def _read(self):
        path, _ = self._paths("default")
        if not path.exists():
            return {"id": self.name, "status": "stopped", "pid": None, "disk": str(self.disk)}
        try:
            state = json.loads(path.read_text())
            state["id"] = self.name
        except (OSError, json.JSONDecodeError, TypeError):
            raise VMError("VM state file is unreadable") from None
        pid = state.get("pid")
        if pid:
            ticks, proc_state = self._proc_info(pid)
            expected = state.get("proc_start_ticks")
            if proc_state == "UNKNOWN":
                state["status"] = "unknown"
            elif ticks is None or proc_state in ("Z", "MISSING") or (expected and ticks != expected):
                try:
                    os.waitpid(int(pid), os.WNOHANG)
                except (ChildProcessError, ProcessLookupError):
                    pass
                state.update(status="stopped", pid=None, paused=False)
                self._write(state)
            elif not expected:
                try:
                    args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
                except OSError:
                    args = []
                expected_disk = str(Path(state.get("disk", self.disk)).resolve()).encode("utf-8")
                disk_identity_matches = any(expected_disk in arg for arg in args)
                if (
                    b"aether-default" in args
                    and any(profile.binary.encode() in arg for profile in PROFILES.values() for arg in args)
                    and disk_identity_matches
                ):
                    state["proc_start_ticks"] = ticks
                    self._write(state)
                    try:
                        os.kill(int(pid), 0)
                        state["status"] = "paused" if state.get("paused") else "running"
                    except ProcessLookupError:
                        state.update(status="stopped", pid=None, paused=False)
                        self._write(state)
                else:
                    state.update(status="stopped", pid=None, paused=False)
                    self._write(state)
            else:
                try:
                    os.kill(int(pid), 0)
                    if state.get("status") != "unknown":
                        state["status"] = "paused" if state.get("paused") else "running"
                except ProcessLookupError:
                    state.update(status="stopped", pid=None, paused=False)
                    self._write(state)
                except PermissionError:
                    state["status"] = "unknown"
        return state

    def reconcile(self):
        """Reconcile persisted state against process identity and the live QMP control socket.

        This never autostarts or signals a guest. Ambiguous live state is retained
        as unknown so fleet admission and lifecycle actions fail closed.
        """
        return self._locked_call(self._reconcile_unlocked)

    def _reconcile_unlocked(self):
        state = self._read()
        status = state.get("status")
        result = {"id": self.name, "status": status, "action": "no_change"}

        if status in ("running", "paused"):
            try:
                qmp_status = self._qmp("query-status")
            except VMError as error:
                state.update(
                    status="unknown",
                    reconciliation="qmp_unavailable",
                    reconciliation_error=str(error),
                    reconciled_at=time.time(),
                )
                self._write(state)
                return {"id": self.name, "status": "unknown", "action": "retained_fail_closed", "reason": str(error)}

            expected_running = status == "running"
            observed_running = qmp_status.get("running") if isinstance(qmp_status, dict) else None
            observed_state = qmp_status.get("status") if isinstance(qmp_status, dict) else None
            if (
                type(observed_running) is not bool
                or observed_running != expected_running
                or not isinstance(observed_state, str)
                or not observed_state
            ):
                state.update(
                    status="unknown",
                    reconciliation="qmp_state_mismatch",
                    reconciliation_error="QMP state does not match persisted lifecycle state",
                    reconciled_at=time.time(),
                )
                self._write(state)
                return {"id": self.name, "status": "unknown", "action": "retained_fail_closed", "qmp": qmp_status}
            state.update(reconciliation="verified", qmp_status=observed_state, reconciled_at=time.time())
            self._write(state)
            return {"id": self.name, "status": status, "action": "verified", "qmp_status": observed_state}

        if status == "unknown":
            pid = state.get("pid")
            expected_ticks = state.get("proc_start_ticks")
            current_ticks, proc_state = self._proc_info(pid) if pid else (None, "MISSING")
            if (
                pid
                and expected_ticks
                and current_ticks == expected_ticks
                and proc_state not in ("Z", "MISSING", "UNKNOWN")
            ):
                try:
                    qmp_status = self._qmp("query-status")
                except VMError as error:
                    return {
                        "id": self.name,
                        "status": "unknown",
                        "action": "retained_fail_closed",
                        "reason": str(error),
                    }
                if (
                    isinstance(qmp_status, dict)
                    and type(qmp_status.get("running")) is bool
                    and isinstance(qmp_status.get("status"), str)
                    and qmp_status.get("status")
                ):
                    recovered_status = "running" if qmp_status["running"] else "paused"
                    state.update(
                        status=recovered_status,
                        paused=(recovered_status == "paused"),
                        reconciliation="verified",
                        qmp_status=qmp_status.get("status"),
                        reconciled_at=time.time(),
                    )
                    self._write(state)
                    return {
                        "id": self.name,
                        "status": recovered_status,
                        "action": "verified",
                        "qmp_status": qmp_status.get("status"),
                    }
                return {
                    "id": self.name,
                    "status": "unknown",
                    "action": "retained_fail_closed",
                    "reason": "QMP returned an invalid status",
                }
            if proc_state == "UNKNOWN":
                return {
                    "id": self.name,
                    "status": "unknown",
                    "action": "retained_fail_closed",
                    "reason": "process identity is inaccessible",
                }
            state.update(
                status="stopped", pid=None, paused=False, reconciliation="verified_stopped", reconciled_at=time.time()
            )
            self._write(state)
            status = "stopped"

        if status == "stopped":
            # Only remove sockets at manager-owned paths, and only after _read()
            # has established that no recorded QEMU process remains.
            qmp_path = self.qmp_path
            agent_path = self.agent_dir / "agent.sock"
            qmp_path.unlink(missing_ok=True)
            agent_path.unlink(missing_ok=True)
            state.update(
                status="stopped", pid=None, paused=False, reconciliation="verified_stopped", reconciled_at=time.time()
            )
            self._write(state)
            result.update(status="stopped", action="stale_sockets_cleaned")
            return result

        return {
            "id": self.name,
            "status": "unknown",
            "action": "retained_fail_closed",
            "reason": "unrecognized persisted lifecycle state",
        }

    def status(self):
        return self._read()

    def log_tail(self, max_bytes=8192):
        if type(max_bytes) is not int or not 1 <= max_bytes <= 65536:
            raise VMError("Log read size must be 1..65536 bytes")
        _, path = self._paths("default")
        if not path.exists():
            return {"log": "", "path": str(path)}
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - max_bytes))
            data = stream.read(max_bytes)
        return {"log": data.decode("utf-8", errors="replace"), "path": str(path)}

    def _guest_agent_args(self):
        """Attach the optional QEMU guest-agent virtio-serial channel."""
        socket_path = self.agent_dir / "agent.sock"
        if len(os.fsencode(socket_path)) > MAX_SOCKET_PATH:
            raise VMError("Guest-agent socket path is too long for a Unix-domain socket")
        return [
            "-chardev",
            f"socket,path={socket_path},server=on,wait=off,id=qga0",
            "-device",
            "virtio-serial-pci",
            "-device",
            "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0",
        ], str(socket_path)

    def guest_agent(self, command="guest-info"):
        """Run one allowlisted, read-only guest-agent query."""
        state = self._read()
        if state.get("status") not in ("running", "paused"):
            return {"available": False, "reason": "VM is not running", "socket": str(self.agent_dir / "agent.sock")}
        socket_path = str(self.agent_dir / "agent.sock")
        try:
            result = GuestAgentClient(socket_path).request(command)
            return dict(result, socket=socket_path)
        except GuestAgentError as error:
            return {"available": False, "command": command, "socket": socket_path, "reason": str(error)}

    def serial_tail(self, max_bytes=16384):
        """Read bounded guest serial output; this is an observation endpoint, not an input console."""
        if type(max_bytes) is not int or not 1 <= max_bytes <= 65536:
            raise VMError("Serial read size must be 1..65536 bytes")
        path = self.vm_dir / "default.serial.log"
        if not path.exists():
            return {"log": "", "path": str(path), "available": False}
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - max_bytes))
            data = stream.read(max_bytes)
        return {"log": data.decode("utf-8", errors="replace"), "path": str(path), "available": True}

    def preflight(self):
        arch = self._arch()
        qemu, img, kvm = arch.qemu(), shutil.which("qemu-img"), arch.kvm_accessible()
        kernel, rootfs = arch.kernel_path(ROOT), arch.rootfs_path(ROOT)
        return {
            "guest_arch": arch.name,
            "firmware_ready": arch.firmware_args() is not None,
            "qemu": qemu,
            "qemu_img": img,
            "kvm_device": kvm,
            "disk_exists": self.disk.is_file(),
            "disk": str(self.disk),
            "tcg_available": bool(qemu),
            "kvm_available": bool(qemu and kvm),
            "network_mode": "user-nat",
            "host_forwards": self._network_args()[1],
            "ready_for_tcg": bool(qemu and self.disk.is_file()),
            "ready_for_kvm": bool(qemu and kvm and self.disk.is_file()),
            "aetheros_kernel": str(kernel),
            "aetheros_rootfs": str(rootfs),
            "aetheros_ready": bool(qemu and img and kernel.is_file() and rootfs.is_file()),
        }

    def create_disk(self, size_gib=16, base=None):
        """``base`` is a finished image that this disk starts from and stores only its differences to."""
        return self._locked_call(self._create_disk_unlocked, size_gib, base)

    def _create_disk_unlocked(self, size_gib=16, base=None):
        if type(size_gib) is not int or not 4 <= size_gib <= 512:
            raise VMError("Disk size must be an integer from 4 to 512 GiB")
        tool = shutil.which("qemu-img")
        if not tool:
            raise VMError("qemu-img is not installed")
        self.disk.parent.mkdir(parents=True, exist_ok=True)
        if self.disk.exists():
            raise VMError("Refusing to overwrite an existing virtual disk")
        backing = ["-b", str(base), "-F", "qcow2"] if base else []
        size = f"{size_gib}G"
        subprocess.run(
            [tool, "create", "-f", "qcow2", *self.features().create_options(), *backing, str(self.disk), size],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return {"disk": str(self.disk), "size_gib": size_gib, "created": True}

    def _network_args(self):
        """Configure isolated user-mode NAT with optional loopback-only host forwards.

        The configured per-instance environment variable is a comma-separated list of HOSTPORT:GUESTPORT pairs.
        No wildcard or external host bind is accepted.
        """
        raw = os.environ.get(self.network_forwards_env, "").strip()
        forwards = []
        if raw:
            seen = set()
            for item in raw.split(","):
                parts = item.strip().split(":")
                if len(parts) != 2 or not all(part.isdigit() for part in parts):
                    raise VMError(self.network_forwards_env + " entries must be HOSTPORT:GUESTPORT")
                host_port, guest_port = map(int, parts)
                if not (1024 <= host_port <= 65535 and 1 <= guest_port <= 65535):
                    raise VMError("Host forwards require host ports 1024..65535 and guest ports 1..65535")
                if host_port in seen:
                    raise VMError(f"Duplicate host-forward port: {host_port}")
                seen.add(host_port)
                forwards.append({"host": "127.0.0.1", "host_port": host_port, "guest_port": guest_port})
        if len(forwards) > 8:
            raise VMError("At most eight loopback host forwards are permitted")
        netdev = "user,id=net0"
        for item in forwards:
            netdev += ",hostfwd=tcp:127.0.0.1:{}-:{}".format(item["host_port"], item["guest_port"])
        return ["-netdev", netdev, "-device", "virtio-net-pci,netdev=net0,romfile="], forwards

    def inspect(self):
        """Return QMP-backed VM, vCPU and block-device observations when running."""
        state = self._read()
        result = {
            "state": state,
            "network": {"mode": "user-nat", "host_forwards": state.get("host_forwards", [])},
            "serial_log": self.serial_tail(),
        }
        if state.get("status") not in ("running", "paused"):
            result["qmp"] = {"available": False, "reason": "VM is not running"}
            return result
        qmp = {}
        for command in ("query-status", "query-cpus-fast", "query-block"):
            try:
                qmp[command] = self._qmp(command)
            except VMError as error:
                qmp[command] = {"error": str(error)}
        result["qmp"] = {"available": True, "observations": qmp}
        return result

    @staticmethod
    def _arch():
        try:
            return guest_arch()
        except ValueError as error:
            raise VMError(str(error)) from None

    def features(self):
        return GuestFeatures(self.vm_dir, self._arch())

    def set_features(self, changes):
        """Choose optional hardware for the next start."""

        def save():
            if self._read().get("status") != "stopped":
                raise VMError("stop the guest before changing its hardware")
            return {"features": self.features().save(changes, self.disk)}

        return self._locked_call(save)

    def _qemu_command(self, qemu, accelerator, memory_mib, cpus, boot_args, disk):
        """Build the command shared by every boot mode; only ``boot_args`` differ."""
        network_args, host_forwards = self._network_args()
        agent_args, agent_socket = self._guest_agent_args()
        command = [
            qemu,
            *firmware_folder(),
            "-no-user-config",
            "-nodefaults",
            "-name",
            "aether-default",
            *self._arch().machine_args(accelerator),
            "-m",
            str(memory_mib),
            "-smp",
            str(cpus),
            *boot_args,
            "-drive",
            f"file={disk},if=virtio,format=qcow2",
            *network_args,
            *agent_args,
            *self._cloud_init_args(),
            "-display",
            "none",
            "-serial",
            "file:{}".format(self.vm_dir / "default.serial.log"),
            "-monitor",
            "none",
            "-no-reboot",
        ]
        try:
            command, chosen = self.features().apply(
                command, disk == self.disk, DATA_DIR / "workspace" / "files", self.agent_dir
            )
        except FeatureError as error:
            raise VMError(str(error)) from error
        return command, {"host_forwards": host_forwards, "guest_agent_socket": agent_socket, **chosen}

    def _validate_resources(self, memory_mib, cpus, accelerator):
        if type(memory_mib) is not int or not 512 <= memory_mib <= 65536:
            raise VMError("Memory must be 512–65536 MiB")
        if type(cpus) is not int or not 1 <= cpus <= 64:
            raise VMError("CPU count must be 1–64")
        if accelerator not in ("auto", "kvm", "tcg"):
            raise VMError("Accelerator must be auto, kvm or tcg")
        arch = self._arch()
        qemu, kvm = arch.qemu(), arch.kvm_accessible()
        if not qemu:
            raise VMError(f"{arch.binary} is not installed")
        if accelerator == "kvm" and not kvm:
            raise VMError("KVM requested but /dev/kvm is unavailable")
        selected = "kvm" if accelerator == "kvm" or (accelerator == "auto" and kvm) else "tcg"
        return qemu, selected

    def _qmp_response(self, stream):
        while True:
            line = stream.readline()
            if not line:
                raise VMError("QMP socket closed before a command response")
            message = json.loads(line)
            if "return" in message or "error" in message:
                return message

    def _qmp(self, command, arguments=None, timeout=3):
        state = self._read()
        path = state.get("qmp_socket")
        if not path:
            raise VMError("QMP socket is not recorded for this VM")
        deadline = time.monotonic() + 2
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        while True:
            try:
                sock.connect(path)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                sock.close()
                if time.monotonic() >= deadline:
                    raise VMError("QMP socket is not ready") from None
                time.sleep(0.1)
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(timeout)
        try:
            with sock.makefile("rwb") as stream:
                greeting = json.loads(stream.readline())
                while "event" in greeting:  # QEMU can still be telling the previous connection something
                    greeting = json.loads(stream.readline())
                if "QMP" not in greeting:
                    raise VMError("Invalid QMP greeting")
                stream.write(b'{"execute":"qmp_capabilities"}\r\n')
                stream.flush()
                response = self._qmp_response(stream)
                if "error" in response:
                    raise VMError("QMP capability negotiation failed")
                payload = {"execute": command}
                if arguments:
                    payload["arguments"] = arguments
                stream.write(json.dumps(payload).encode() + b"\r\n")
                stream.flush()
                response = self._qmp_response(stream)
                if "error" in response:
                    raise VMError("QMP {}: {}".format(command, response["error"]))
                return response.get("return")
        except (OSError, ValueError, json.JSONDecodeError) as error:
            if isinstance(error, VMError):
                raise
            raise VMError(f"QMP command failed: {error}") from error
        finally:
            sock.close()

    def _with_console(self, cmd):
        """Open the serial line for typing too. Records keep the plain form, so copies get a console of their own."""
        cmd = list(cmd)
        if "-serial" not in cmd or not cmd[cmd.index("-serial") + 1].startswith("file:"):
            return cmd
        at = cmd.index("-serial") + 1
        log = cmd[at].removeprefix("file:")
        path = self.agent_dir / "console.sock"
        path.unlink(missing_ok=True)
        cmd[at] = "chardev:console0"
        settings = f"socket,id=console0,path={path},server=on,wait=off,logfile={log},logappend=off"
        return [*cmd, "-chardev", settings]

    def _launch(self, cmd, selected, memory_mib, cpus, disk, boot_mode, extra=None):
        return self._locked_call(self._launch_unlocked, cmd, selected, memory_mib, cpus, disk, boot_mode, extra)

    def _launch_unlocked(self, cmd, selected, memory_mib, cpus, disk, boot_mode, extra=None):
        state = self._read()
        if state.get("status") != "stopped":
            raise VMError("VM state is not safely stopped; inspect the recorded process first")
        if extra and extra.get("guest_agent_socket"):
            Path(extra["guest_agent_socket"]).unlink(missing_ok=True)
        _, log_path = self._paths("default")
        qmp_path = self.qmp_path
        if qmp_path.exists():
            qmp_path.unlink()
        cmd = [*self._with_console(cmd), "-qmp", f"unix:{qmp_path},server=on,wait=off"]
        for attempt in range(20):
            with log_path.open("ab", buffering=0) as log:
                before = log.seek(0, 2)
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    close_fds=True,
                )
            time.sleep(0.25)
            if proc.poll() is None:
                break
            qmp_path.unlink(missing_ok=True)
            with log_path.open("rb") as log:
                log.seek(before)
                locked = b"Failed to get" in log.read(65536)
            # A killed QEMU counts as dead a moment before the system lets go of its disk.
            if not locked or attempt == 19:
                raise VMError("QEMU exited during startup; inspect VM log")
        ticks, _ = self._proc_info(proc.pid)
        if ticks is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
            qmp_path.unlink(missing_ok=True)
            raise VMError("Cannot verify QEMU process identity through procfs")
        record = {
            "id": self.name,
            "status": "running",
            "pid": proc.pid,
            "proc_start_ticks": ticks,
            "paused": False,
            "accelerator": selected,
            "memory_mib": memory_mib,
            "cpus": cpus,
            "disk": str(disk),
            "boot_mode": boot_mode,
            "qmp_socket": str(qmp_path),
            "serial_log": str(self.vm_dir / "default.serial.log"),
            "started_at": time.time(),
        }
        if extra:
            record.update(extra)
        try:
            self._write(record)
        except Exception:
            # Do not leave an unmanaged guest if durable lifecycle state cannot be committed.
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
            qmp_path.unlink(missing_ok=True)
            raise
        return record

    def _cloud_init_args(self):
        """Attach an optional NoCloud seed; VMFleet guests always get unique per-instance media."""
        configured = os.environ.get("AETHER_CLOUD_INIT_DIR")
        vm_base = self.vm_dir.parent
        is_fleet_instance = vm_base.parent.name == "instances"
        if is_fleet_instance:
            local_source = vm_base / "cloud-init"
            if local_source.is_dir() and (local_source / "user-data").is_file():
                source_path = local_source.resolve()
            elif configured:
                configured_root = Path(configured).resolve()
                per_instance = configured_root / vm_base.name
                if per_instance.is_dir() and (per_instance / "user-data").is_file():
                    source_path = per_instance.resolve()
                elif (configured_root / "user-data").is_file():
                    raise VMError(
                        "VMFleet requires per-instance NoCloud input: create cloud-init/user-data "
                        "under each VM directory or provide AETHER_CLOUD_INIT_DIR/<vm-id>/user-data"
                    )
                else:
                    raise VMError(
                        "AETHER_CLOUD_INIT_DIR must contain a user-data directory for VMFleet instance " + vm_base.name
                    )
            else:
                return []
            # Never reuse a global ISO path between fleet guests.
            output = self.vm_dir / "cloud-init-seed.iso"
        else:
            if not configured:
                return []
            source_path = Path(configured).resolve()
            output = Path(os.environ.get("AETHER_CLOUD_INIT_OUTPUT", ROOT / "build/cloud-init/seed.iso")).resolve()

        if not source_path.is_dir():
            raise VMError("AETHER_CLOUD_INIT_DIR must name an existing directory")
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            seedimage.write(source_path, output)
        except (OSError, ValueError) as error:
            raise VMError(f"The first-boot settings disc could not be made: {error}") from error
        return ["-drive", f"file={output},format=raw,if=virtio,readonly=on"]

    def start(self, memory_mib=2048, cpus=2, accelerator="auto"):
        return self._locked_call(self._start_unlocked, memory_mib, cpus, accelerator)

    def _start_unlocked(self, memory_mib=2048, cpus=2, accelerator="auto"):
        if not self.disk.is_file():
            raise VMError("Virtual disk missing; create it first")
        qemu, selected = self._validate_resources(memory_mib, cpus, accelerator)
        firmware = self.features().firmware() or self._arch().firmware_args()
        if firmware is None:
            raise VMError("ARM64 disk boot needs UEFI firmware; install it or set AETHER_ARM_FIRMWARE")
        cmd, details = self._qemu_command(qemu, selected, memory_mib, cpus, firmware, self.disk)
        return self._limited(self._launch_unlocked(cmd, selected, memory_mib, cpus, self.disk, "disk", details))

    def start_aetheros(self, memory_mib=2048, cpus=2, accelerator="auto"):
        return self._locked_call(self._start_aetheros_unlocked, memory_mib, cpus, accelerator)

    def _start_aetheros_unlocked(self, memory_mib=2048, cpus=2, accelerator="auto"):
        arch = self._arch()
        kernel, rootfs = arch.kernel_path(ROOT), arch.rootfs_path(ROOT)
        if not kernel.is_file() or not rootfs.is_file():
            raise VMError(
                "AetherOS boot image missing; build it with make os (or make os-arm64) or set AETHER_KERNEL and AETHER_ROOTFS"
            )
        qemu, selected = self._validate_resources(memory_mib, cpus, accelerator)
        qemu_img = shutil.which("qemu-img")
        if not qemu_img:
            raise VMError("qemu-img is not installed")
        overlay = self.vm_dir / "aetheros-overlay.qcow2"
        if not overlay.exists():
            subprocess.run(
                [qemu_img, "create", "-f", "qcow2", "-F", "raw", "-b", str(rootfs), str(overlay)],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
        # The last console is the main one, so the serial log stays complete when there is also a screen.
        screen = "console=tty0 systemd.wants=getty@tty1.service " if self.features().load()["gpu"] != "none" else ""
        boot = ["-kernel", str(kernel), "-append", f"root=/dev/vda rootwait rw {screen}console={arch.console}"]
        cmd, details = self._qemu_command(qemu, selected, memory_mib, cpus, boot, overlay)
        details.update(kernel=str(kernel), rootfs=str(rootfs))
        return self._limited(self._launch_unlocked(cmd, selected, memory_mib, cpus, overlay, "aetheros-image", details))

    def _limited(self, record):
        """Apply CPU limits, and do not leave a guest running without the ones it was given."""
        from .guest_ops import apply_cpu

        features = record.get("features", {})
        chosen = {name: features[name] for name in ("cpu_percent", "cpu_pins") if features.get(name)}
        try:
            return {**record, **({"cpu": apply_cpu(self, chosen)} if chosen else {})}
        except Exception:
            self._qmp("quit")
            raise

    def pause(self):
        return self._locked_call(self._pause_unlocked)

    def _pause_unlocked(self):
        state = self._read()
        if state.get("status") != "running":
            raise VMError("Only a verified running VM can be paused")
        self._qmp("stop", timeout=120)
        state.update(status="paused", paused=True)
        self._write(state)
        return state

    def resume(self):
        return self._locked_call(self._resume_unlocked)

    def _resume_unlocked(self):
        state = self._read()
        if state.get("status") != "paused":
            raise VMError("Only a verified paused VM can be resumed")
        self._qmp("cont", timeout=120)
        state.update(status="running", paused=False)
        self._write(state)
        return state

    def _wait_for_process_exit(self, pid, expected_ticks, timeout):
        """Wait until the exact recorded process exits; never infer exit from a signal."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            ticks, proc_state = self._proc_info(pid)
            if proc_state == "UNKNOWN":
                return False
            if ticks is None or proc_state in ("Z", "MISSING") or (expected_ticks and ticks != expected_ticks):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def stop(self):
        return self._locked_call(self._stop_unlocked)

    def _stop_unlocked(self):
        state = self._read()
        pid = state.get("pid")
        if not pid or state.get("status") == "stopped":
            return {"id": self.name, "status": "stopped", "pid": None}
        if state.get("status") not in ("running", "paused"):
            raise VMError("Refusing to stop an unverified VM process")
        expected_ticks = state.get("proc_start_ticks")
        current_ticks, proc_state = self._proc_info(pid)
        if current_ticks is None or proc_state == "Z" or (expected_ticks and current_ticks != expected_ticks):
            raise VMError("VM process identity changed before stop; refusing to signal PID")
        try:
            self._qmp("system_powerdown", timeout=3)
        except VMError:
            pass
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            state = self._read()
            if state.get("status") == "stopped":
                break
            time.sleep(0.1)
        state = self._read()
        if state.get("status") != "stopped":
            try:
                self._qmp("quit", timeout=3)
            except VMError:
                current_ticks, proc_state = self._proc_info(pid)
                if current_ticks == expected_ticks and proc_state != "Z":
                    try:
                        os.kill(int(pid), signal.SIGTERM)
                    except ProcessLookupError:
                        pass
            self._wait_for_process_exit(pid, expected_ticks, 5)
        state = self._read()
        if state.get("status") != "stopped":
            current_ticks, proc_state = self._proc_info(pid)
            if current_ticks == expected_ticks and proc_state != "Z":
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if not self._wait_for_process_exit(pid, expected_ticks, 5):
                raise VMError("VM did not exit after SIGKILL; state retained for operator investigation")
            state = self._read()
            if state.get("status") != "stopped":
                state.update(status="stopped", pid=None, paused=False)
        state.update(stopped_at=time.time())
        qmp_path = state.get("qmp_socket")
        if qmp_path:
            Path(qmp_path).unlink(missing_ok=True)
        self._write(state)
        return state

    def _assert_disk_closed(self, active_disk):
        disk_real = str(Path(active_disk).resolve())
        for fd in Path("/proc").glob("[0-9]*/fd/*"):
            try:
                if os.path.realpath(str(fd)) == disk_real:
                    raise VMError(f"Virtual disk is open by PID {fd.parts[2]}; stop that process first")
            except (FileNotFoundError, PermissionError, IndexError):
                continue

    def list_snapshots(self):
        """Return verified snapshot inventory; a sidecar alone is never proof of integrity."""
        items = []
        qemu_img = shutil.which("qemu-img")
        for sidecar in sorted(self.vm_dir.glob("*.qcow2.sha256")):
            disk = sidecar.with_suffix("")
            if not disk.is_file():
                continue
            try:
                expected = sidecar.read_text().split()[0]
                if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected.lower()):
                    raise ValueError("invalid SHA-256 sidecar")
                with disk.open("rb") as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                digest_valid = actual == expected.lower()
            except (OSError, IndexError, ValueError):
                expected, actual, digest_valid = None, None, False
            qcow2_valid = None
            check_error = None
            if digest_valid and qemu_img:
                try:
                    subprocess.run(
                        [qemu_img, "check", str(disk)], check=True, capture_output=True, text=True, timeout=120
                    )
                    qcow2_valid = True
                except (OSError, subprocess.SubprocessError) as error:
                    qcow2_valid = False
                    check_error = str(error)
            items.append(
                {
                    "name": disk.stem,
                    "path": str(disk),
                    "sha256": actual,
                    "sha256_valid": digest_valid,
                    "qcow2_valid": qcow2_valid,
                    "verified": bool(digest_valid and qcow2_valid is True),
                    "verification": "verified"
                    if digest_valid and qcow2_valid is True
                    else "sha256_only"
                    if digest_valid and qcow2_valid is None
                    else "invalid",
                    "error": check_error,
                }
            )
        return {"snapshots": items}

    def restore_snapshot(self, name, confirmation):
        return self._locked_call(self._restore_snapshot_unlocked, name, confirmation)

    def _restore_snapshot_unlocked(self, name, confirmation):
        if (
            not isinstance(name, str)
            or not name
            or len(name) > 48
            or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in name)
        ):
            raise VMError("Snapshot name may contain only letters, numbers, _ and -")
        if confirmation != "RESTORE:" + name:
            raise VMError("Restore confirmation must exactly match RESTORE:" + name)
        state = self._read()
        if state.get("status") != "stopped":
            raise VMError("Stop the VM before restoring")
        source = self.vm_dir / (name + ".qcow2")
        source_sidecar = source.with_suffix(source.suffix + ".sha256")
        if not source.is_file() or not source_sidecar.is_file():
            raise VMError("Snapshot or SHA-256 sidecar is missing")
        expected = source_sidecar.read_text().split()[0]
        with source.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected:
            raise VMError("Snapshot SHA-256 verification failed")
        tool = shutil.which("qemu-img")
        if not tool:
            raise VMError("qemu-img is not installed")
        subprocess.run([tool, "check", str(source)], check=True, capture_output=True, text=True, timeout=120)
        active_disk = Path(state.get("disk", self.disk))
        self._assert_disk_closed(active_disk)
        active_disk.parent.mkdir(parents=True, exist_ok=True)
        stamp = str(int(time.time()))
        backup = active_disk.with_name(active_disk.stem + ".pre-restore-" + stamp + ".qcow2")
        backup_digest = None
        if active_disk.exists():
            if backup.exists():
                raise VMError("Pre-restore backup path already exists")
            subprocess.run(
                [tool, "convert", "-O", "qcow2", str(active_disk), str(backup)],
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
            subprocess.run([tool, "check", str(backup)], check=True, capture_output=True, text=True, timeout=120)
            with backup.open("rb") as stream:
                backup_digest = hashlib.file_digest(stream, "sha256").hexdigest()
            backup.with_suffix(backup.suffix + ".sha256").write_text(backup_digest + "  " + backup.name + "\n")
        tmp = active_disk.with_name("." + active_disk.name + ".restore.tmp.qcow2")
        if tmp.exists():
            raise VMError("A previous restore temporary file needs inspection")
        try:
            subprocess.run(
                [tool, "convert", "-O", "qcow2", str(source), str(tmp)],
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
            subprocess.run([tool, "check", str(tmp)], check=True, capture_output=True, text=True, timeout=120)
            os.replace(tmp, active_disk)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        state.update(disk=str(active_disk), status="stopped", pid=None, paused=False)
        self._write(state)
        with active_disk.open("rb") as stream:
            restored_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return {
            "restored": name,
            "disk": str(active_disk),
            "sha256": restored_digest,
            "pre_restore_backup": str(backup) if backup_digest else None,
            "pre_restore_backup_sha256": backup_digest,
        }

    def snapshot(self, name):
        return self._locked_call(self._snapshot_unlocked, name)

    def _snapshot_unlocked(self, name):
        if self.features().load()["encrypted_disk"]:
            raise VMError("Snapshots of encrypted disks are not supported, because the copy would not be protected")
        if (
            not isinstance(name, str)
            or not name
            or len(name) > 48
            or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in name)
        ):
            raise VMError("Snapshot name may contain only letters, numbers, _ and -")
        state = self._read()
        if state.get("status") != "stopped":
            raise VMError("Stop the VM before snapshotting")
        active_disk = Path(state.get("disk", self.disk))
        if not active_disk.is_file():
            raise VMError("Virtual disk does not exist")
        self._assert_disk_closed(active_disk)
        tool = shutil.which("qemu-img")
        if not tool:
            raise VMError("qemu-img is not installed")
        dest = self.vm_dir / (name + ".qcow2")
        sidecar = dest.with_suffix(dest.suffix + ".sha256")
        tmp = self.vm_dir / ("." + name + ".tmp.qcow2")
        side_tmp = self.vm_dir / ("." + name + ".tmp.sha256")
        if dest.exists() or sidecar.exists() or tmp.exists() or side_tmp.exists():
            raise VMError("Snapshot name already exists or a prior snapshot operation needs inspection")
        try:
            subprocess.run(
                [tool, "convert", "-O", "qcow2", str(active_disk), str(tmp)],
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
            subprocess.run([tool, "check", str(tmp)], check=True, capture_output=True, text=True, timeout=120)
            with tmp.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            os.replace(tmp, dest)
            side_tmp.write_text(digest + "  " + dest.name + "\n")
            os.replace(side_tmp, sidecar)
        except Exception:
            tmp.unlink(missing_ok=True)
            side_tmp.unlink(missing_ok=True)
            if dest.exists() and not sidecar.exists():
                dest.unlink(missing_ok=True)
            raise
        return {"snapshot": name, "path": str(dest), "sha256": digest, "created": True}
