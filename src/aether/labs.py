"""AETHER's own kernels as machines you can start, watch and type into: the microkernel and the Lattice hypervisor.

They run in an emulated ARM64 computer, on any host. On the microkernel you also get its files and its web server.
"""

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .config import ROOT, SHARE
from .guest_arch import firmware_folder

BUILT = ROOT / "microkernel/target/aarch64-unknown-none-softfloat/release"
INSTALLED = SHARE / "kernels"
QEMU = "qemu-system-aarch64"
DISK_BYTES = 16 << 20
MAX_FILE = 4 << 20


class LabError(ValueError):
    pass


class Lab(NamedTuple):
    title: str
    about: str
    setting: str  # names the kernel file, if it is somewhere else
    built: str
    released: str
    cores: int
    memory_mib: int
    ends: bool  # it does its work and turns itself off


LABS = {
    "microkernel": Lab(
        "AETHER microkernel",
        "A capability microkernel in Rust. Drivers, files, network, web server and shell are separate programs that "
        "restart when they crash. Type help.",
        *("AETHER_MICROKERNEL", "aether-mk-kernel", "aether-microkernel-arm64.elf", 4, 256, False),
    ),
    "lattice": Lab(
        "Lattice hypervisor",
        "A hypervisor in Rust that boots straight on the processor. It runs hostile machines beside the microkernel "
        "and shows how each attack is stopped. With a Linux kernel it also copies a running Linux six times.",
        *("AETHER_LATTICE", "aether-lattice", "aether-lattice-arm64.elf", 1, 1024, True),
    ),
}


def find(setting, *names):
    """A kernel file: where its variable says, from this source tree, or installed."""
    chosen = os.environ.get(setting)
    places = [Path(chosen)] if chosen else [BUILT / names[0], *(INSTALLED / name for name in names)]
    return next((path for path in places if path.is_file()), None)


class Labs:
    def __init__(self, folder, audit=lambda *_: None):
        self.folder, self.audit = Path(folder), audit
        self._lock, self._children = threading.RLock(), {}

    def _lab(self, name):
        if name not in LABS:
            raise LabError(f"the labs are {', '.join(LABS)}")
        return LABS[name]

    def socket(self, name):
        self._lab(name)
        return self.folder / name / "console.sock"

    def _state(self, name):
        try:
            state = json.loads((self.folder / name / "state.json").read_text())
            command = Path(f"/proc/{state['pid']}/cmdline").read_bytes()
        except (OSError, ValueError, KeyError):
            return None
        return state if str(self.socket(name)).encode() in command else None  # another program may have the number now

    def status(self, name):
        lab, state = self._lab(name), self._state(name)
        child = self._children.get(name)
        if child:
            child.poll()
        missing = [] if shutil.which(QEMU) else [f"{QEMU} is not installed"]
        if not find(lab.setting, lab.built, lab.released):
            missing.append("its kernel is not here; run microkernel/build.sh")
        answer = {"id": name, "title": lab.title, "about": lab.about, "cores": lab.cores, "memory_mib": lab.memory_mib}
        why = None
        if child and child.returncode:
            log = (self.folder / name / "qemu.log").read_text(errors="replace").strip()[-600:]
            sort = f"signal {-child.returncode}" if child.returncode < 0 else f"code {child.returncode}"
            why = f"It ended by itself, with {sort}. {log}".strip()
        return {
            **answer,
            "status": "running" if state else "stopped",
            "why": None if state else why,
            "since": state["since"] if state else None,
            "web": bool(state and state.get("port")),
            "ends_by_itself": lab.ends,
            "missing": missing,
        }

    def list(self):
        return {"labs": [self.status(name) for name in LABS]}

    def _command(self, name, lab, folder, port):
        kernel = find(lab.setting, lab.built, lab.released)
        head = [
            QEMU,
            *firmware_folder(),
            "-m",
            str(lab.memory_mib),
            "-smp",
            str(lab.cores),
            "-display",
            "none",
            "-monitor",
            "none",
        ]
        line = f"socket,id=line,path={folder / 'console.sock'},server=on,wait=on,logfile={folder / 'console.log'}"
        head += ["-chardev", line, "-serial", "chardev:line", "-kernel", str(kernel)]
        if name == "lattice":
            head += ["-machine", "virt,virtualization=on,gic-version=2", "-cpu", "max", "-nic", "none", "-no-reboot"]
            linux = os.environ.get("AETHER_LATTICE_LINUX") or os.environ.get("AETHER_ARM64_KERNEL")
            guest = find("AETHER_LATTICE_GUEST", "aether-lattice-guest", "aether-lattice-guest-arm64.elf")
            if linux and Path(linux).is_file() and guest:
                bundle, pack = folder / "bundle", ROOT / "microkernel/lattice/bundle.py"
                pack = pack if pack.is_file() else INSTALLED / "bundle.py"
                subprocess.run([sys.executable, pack, linux, guest, bundle], check=True, timeout=60)
                head += ["-device", f"loader,file={bundle},addr=0x48000000,force-raw=on"]
            return head
        disk = folder / "disk"
        if not disk.exists():
            with disk.open("wb") as stream:
                stream.truncate(DISK_BYTES)
        head += ["-machine", "virt,gic-version=2", "-cpu", "max", "-append", "live"]
        head += ["-global", "virtio-mmio.force-legacy=false", "-drive", f"file={disk},if=none,id=d,format=raw"]
        head += ["-device", "virtio-blk-device,drive=d,bus=virtio-mmio-bus.0"]
        head += ["-netdev", f"user,id=n,hostfwd=tcp:127.0.0.1:{port}-:80"]
        head += ["-device", "virtio-net-device,netdev=n,bus=virtio-mmio-bus.8"]
        return [*head, "-device", "virtio-rng-device,bus=virtio-mmio-bus.16"]

    def start(self, name):
        lab = self._lab(name)
        with self._lock:
            now = self.status(name)
            if now["status"] == "running":
                return now
            if now["missing"]:
                raise LabError("; ".join(now["missing"]))
            folder = self.folder / name
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            (folder / "console.sock").unlink(missing_ok=True)
            with socket.create_server(("127.0.0.1", 0)) as free:
                port = free.getsockname()[1]
            command = self._command(name, lab, folder, port)
            with (folder / "qemu.log").open("wb") as log:
                child = subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
                )
            self._children[name] = child
            state = {"pid": child.pid, "since": time.time(), "port": None if lab.ends else port}
            (folder / "state.json").write_text(json.dumps(state))
            end = time.monotonic() + 15
            while not (folder / "console.sock").exists():
                if child.poll() is not None or time.monotonic() > end:
                    self.stop(name)
                    raise LabError("it did not start: " + (folder / "qemu.log").read_text(errors="replace")[-400:])
                time.sleep(0.02)
        self.audit("authenticated_operator", "lab_started", f"lab:{name}", {})
        return self.status(name)

    def stop(self, name):
        self._lab(name)
        with self._lock:
            state, child = self._state(name), self._children.pop(name, None)
            if state:
                os.kill(state["pid"], signal.SIGTERM)
                end = time.monotonic() + 5
                while self._state(name) and time.monotonic() < end:
                    if child:
                        child.poll()
                    time.sleep(0.05)
                if self._state(name):
                    os.kill(state["pid"], signal.SIGKILL)
            if child:
                child.wait(5)
            (self.folder / name / "state.json").unlink(missing_ok=True)
        if state:
            self.audit("authenticated_operator", "lab_stopped", f"lab:{name}", {})
        return self.status(name)

    def erase(self, name, confirmation):
        """Give the microkernel an empty disk."""
        if confirmation != f"ERASE:{name}":
            raise LabError(f"confirm with ERASE:{name}")
        with self._lock:
            if self._state(name):
                raise LabError("stop it first")
            (self.folder / name / "disk").unlink(missing_ok=True)
        return self.status(name)

    # --- the microkernel's own web server -------------------------------------

    def _web(self, name, path="", data=None):
        state = self._state(name)
        if not state or not state.get("port"):
            raise LabError("the microkernel is not running")
        url = f"http://127.0.0.1:{state['port']}/{path}"
        try:
            with urlopen(Request(url, data, method="GET" if data is None else "PUT"), timeout=30) as answer:
                return answer.read(MAX_FILE + 1)
        except HTTPError as error:
            raise LabError(f"the microkernel said {error.code}: {error.read(200).decode(errors='replace')}") from None
        except OSError as error:
            raise LabError(f"the microkernel's web server did not answer: {error}") from None

    def files(self, name):
        page = self._web(name).decode(errors="replace")
        found = re.findall(r"<a href=/files/([^>]+)>[^<]*</a> (\d+) bytes", page)
        return {"files": [{"name": file, "bytes": int(size)} for file, size in found]}

    def _file(self, file):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", str(file)):
            raise LabError("a file's name is letters, digits, dots and dashes")
        return "files/" + quote(file)

    def read(self, name, file):
        return self._web(name, self._file(file))

    def write(self, name, file, data):
        if not 0 < len(data) <= MAX_FILE:
            raise LabError(f"a file is up to {MAX_FILE >> 20} MiB")
        self._web(name, self._file(file), data)
        return {"written": file, "bytes": len(data)}
