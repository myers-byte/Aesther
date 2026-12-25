"""Optional hardware for a QEMU guest, chosen while it is stopped and applied at its next start."""

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from . import slicing
from .config import DATA_DIR
from .hostctl import ADDRESS, HostDevices
from .modelgate import forward

OVMF_CODE = ("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd", "/usr/share/OVMF/OVMF_CODE.secboot.fd")
OVMF_VARS = ("/usr/share/OVMF/OVMF_VARS_4M.ms.fd", "/usr/share/OVMF/OVMF_VARS.ms.fd")

# name: (default, allowed values or None for a special check, what it adds)
CATALOGUE = {
    "tpm": (False, (False, True), "Private TPM 2.0 for measured boot and sealed keys (swtpm)"),
    "secure_boot": (False, (False, True), "UEFI Secure Boot with the standard keys; x86_64 disk boot (OVMF)"),
    "encrypted_disk": (False, (False, True), "LUKS encryption for the main disk; choose it before creating the disk"),
    "rng": (True, (False, True), "Fast random numbers from the host (virtio-rng)"),
    "generation_id": (True, (False, True), "Tells an x86_64 guest it was copied, so it reseeds its random numbers"),
    "balloon": (True, (False, True), "Return unused guest memory to the host, live (virtio-balloon)"),
    "autosize_from_mib": (0, None, "Shrink and grow the guest's memory with its use, never below this; 0 is off"),
    "secrets": (
        False,
        (False, True),
        "Let the guest read the secrets you allow it at http://10.0.2.100/v1/secrets/NAME",
    ),
    "gpu": ("none", ("none", "virtio", "gl"), "Screen: virtio-gpu, or gl to render on the host's GPU"),
    "hardware": (
        "virtio",
        ("virtio", "compatible", "retro"),
        "virtio is fastest; compatible suits Windows and others without its drivers; retro suits 1990s and hobby systems",
    ),
    "disc": ("", None, "An installer image to boot when the disk is empty, as sha256:…"),
    "watchdog": (False, (False, True), "Reset the guest if it stops responding (i6300esb)"),
    "crash_notice": (True, (False, True), "Report guest kernel crashes (pvpanic)"),
    "io_thread": (True, (False, True), "Run disk work on its own host thread"),
    "trim": (True, (False, True), "Give deleted blocks back to the host disk"),
    "shared_folder": (
        False,
        (False, True),
        "Share the job workspace with the guest, read-only (virtio-9p, tag workspace)",
    ),
    "network": ("nat", ("nat", "isolated"), "isolated blocks the guest from the host and the internet"),
    "private_network": ("", None, "A second network card in one of your private networks, with its own rules"),
    "ai": (False, (False, True), "Let the guest use this computer's local AI model at http://10.0.2.100/v1"),
    "pci_devices": ([], None, "Host devices given to this guest, prepared with: sudo aether host assign (VFIO)"),
    "max_cpus": (0, None, "Allow CPUs to be added while running, up to this many; x86_64"),
    "cpu_pins": ([], None, "Host CPUs for each virtual CPU, for steady timing"),
    "cpu_percent": (0, None, "Limit to this share of host CPU time; 100 is one full CPU, 0 is no limit"),
}
DEFAULTS = {name: item[0] for name, item in CATALOGUE.items()}
# State that lives outside QEMU's memory and disk, so a branch could not copy it.
NOT_BRANCHABLE = ("tpm", "secure_boot", "encrypted_disk", "shared_folder", "pci_devices", "ai", "secrets")


NETWORK_NAME = r"[a-z][a-z0-9-]{0,30}"


class FeatureError(ValueError):
    pass


def mac_of(network, guest):
    return b"\x52\x54\x4e" + hashlib.sha256(f"{network}/{guest}".encode()).digest()[:3]


def card(name, guest, folder):
    """The guest's side of the cable."""
    mac = mac_of(name, guest).hex(":")
    return [
        *("-netdev", f"stream,id=net1,server=on,addr.type=unix,addr.path={folder / 'net.sock'}"),
        *("-device", f"virtio-net-pci,netdev=net1,mac={mac},romfile="),
    ]


@lru_cache(maxsize=8)
def can_protect_memory(qemu):
    """Whether this QEMU can map a memory file privately without being able to change it (8.2 and later)."""
    try:
        listed = subprocess.run(
            [qemu, "-object", "memory-backend-file,help"], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "rom=" in listed.stdout


def _first(paths):
    return next((path for path in paths if Path(path).is_file()), None)


def validate(changes):
    if not isinstance(changes, dict) or not changes:
        raise FeatureError("choose at least one feature")
    for name, value in changes.items():
        if name not in CATALOGUE:
            raise FeatureError(f"unknown feature {name}; choose from {', '.join(CATALOGUE)}")
        allowed = CATALOGUE[name][1]
        if allowed is not None and not any(value is item or (type(value) is str and value == item) for item in allowed):
            raise FeatureError(f"{name} must be one of {', '.join(map(str, allowed))}")
        if name == "autosize_from_mib" and (type(value) is not int or not (value == 0 or 256 <= value <= 65536)):
            raise FeatureError("autosize_from_mib must be 0, or from 256 to 65536")
        if name == "max_cpus" and (type(value) is not int or not 0 <= value <= 64):
            raise FeatureError("max_cpus must be from 0 to 64")
        if name == "cpu_percent" and (type(value) is not int or not (value == 0 or 5 <= value <= 6400)):
            raise FeatureError("cpu_percent must be 0, or from 5 to 6400")
        if name == "pci_devices" and not (
            isinstance(value, list) and len(value) <= 8 and all(ADDRESS.fullmatch(str(item)) for item in value)
        ):
            raise FeatureError("pci_devices must list up to 8 addresses like 0000:01:00.0")
        if name == "disc" and not (
            value == "" or (isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value))
        ):
            raise FeatureError("disc must be an image like sha256:…, or empty")
        if name == "private_network" and not re.fullmatch(rf"({NETWORK_NAME})?", str(value)):
            raise FeatureError("private_network must be the name of a private network, or empty")
        if name == "cpu_pins":
            usable = os.sched_getaffinity(0)
            if not isinstance(value, list) or not all(type(cpu) is int and cpu in usable for cpu in value):
                raise FeatureError(f"cpu_pins must list host CPUs from {sorted(usable)}")
    return changes


class GuestFeatures:
    def __init__(self, vm_dir, arch):
        self.dir, self.arch = Path(vm_dir), arch
        self.file = self.dir / "features.json"
        self.key = Path(os.environ.get("AETHER_DISK_KEY_DIR", self.dir)) / f"{self._name()}.key"

    def _name(self):
        return "disk" if self.dir.name != "state" else self.dir.parent.name

    def load(self):
        try:
            saved = json.loads(self.file.read_text())
        except FileNotFoundError:
            saved = {}
        return DEFAULTS | {name: value for name, value in saved.items() if name in DEFAULTS}

    def save(self, changes, disk):
        validate(changes)
        if "encrypted_disk" in changes and disk.exists() and changes["encrypted_disk"] != self.load()["encrypted_disk"]:
            raise FeatureError("choose encryption before creating the disk")
        chosen = self.load() | changes
        self.check(chosen)
        partial = self.file.with_suffix(".tmp")
        partial.write_text(json.dumps(chosen, indent=2) + "\n")
        os.replace(partial, self.file)
        return chosen

    def check(self, chosen):
        """Fail early, naming what is missing, instead of silently leaving a feature out."""
        x86 = self.arch.name == "x86_64"
        if chosen["secure_boot"] and not (x86 and _first(OVMF_CODE) and _first(OVMF_VARS)):
            raise FeatureError("secure_boot needs an x86_64 guest and the ovmf package")
        if chosen["tpm"] and not shutil.which("swtpm"):
            raise FeatureError("tpm needs the swtpm package")
        if chosen["max_cpus"] and not x86:
            raise FeatureError("CPUs can be added live only to x86_64 guests")
        if chosen["gpu"] == "gl" and not list(Path("/dev/dri").glob("renderD*")):
            raise FeatureError("gpu gl needs a host GPU with a render device in /dev/dri")
        if chosen["hardware"] == "retro" and not x86:
            raise FeatureError("retro hardware is an old PC, so it needs an x86_64 guest")
        if chosen["hardware"] != "virtio" and not x86:
            raise FeatureError("ARM64 guests use virtio hardware")
        if chosen["hardware"] == "retro" and (chosen["secure_boot"] or chosen["tpm"]):
            raise FeatureError("retro hardware has no Secure Boot or TPM")
        if chosen["cpu_percent"]:
            slicing.require()
        for address in chosen["pci_devices"]:
            if not HostDevices().ready(address):
                raise FeatureError(f"{address} still belongs to the host; run: sudo aether host assign {address}")
        if chosen["pci_devices"] and not self.arch.kvm_accessible():
            raise FeatureError("passing through a device needs KVM")

    # --- disk ---------------------------------------------------------------

    def disk_key(self, create=False):
        if create and not self.key.exists():
            handle = os.open(self.key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(handle, "w") as stream:
                stream.write(secrets.token_hex(32))
        if not self.key.is_file():
            raise FeatureError(f"the disk key {self.key} is missing")
        return ["--object", f"secret,id=disk0,file={self.key}"]

    def create_options(self):
        if not self.load()["encrypted_disk"]:
            return []
        return [*self.disk_key(create=True), "-o", "encrypt.format=luks,encrypt.key-secret=disk0"]

    # --- command line -------------------------------------------------------

    def firmware(self):
        """Secure Boot firmware with this guest's own variable store, or ``None``."""
        if not self.load()["secure_boot"]:
            return None
        variables = self.dir / "uefi-vars.fd"
        if not variables.exists():
            shutil.copyfile(_first(OVMF_VARS), variables)
        return [
            *("-global", "driver=cfi.pflash01,property=secure,value=on"),
            *("-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={_first(OVMF_CODE)}"),
            *("-drive", f"if=pflash,format=raw,unit=1,file={variables}"),
        ]

    def apply(self, command, main_disk, workspace, agent_dir):
        """Add the chosen devices to a QEMU command. ``main_disk`` is false for the AetherOS overlay."""
        chosen, x86 = self.load(), self.arch.name == "x86_64"
        self.check(chosen)
        command = list(command)

        def edit(option, change):
            index = command.index(option) + 1
            command[index] = change(command[index])

        def add(*items):
            command.extend(items)

        disk = next(i for i, item in enumerate(command) if item.endswith(",if=virtio,format=qcow2"))
        if chosen["trim"]:
            command[disk] += ",discard=unmap,detect-zeroes=unmap"
        if chosen["encrypted_disk"] and main_disk:
            command[disk] += ",encrypt.format=luks,encrypt.key-secret=disk0"
            add("-object", self.disk_key()[1])
        if chosen["disc"]:
            add(*self._disc(chosen))
        if chosen["hardware"] != "virtio":
            self._without_virtio(command, chosen["hardware"])
        if chosen["io_thread"] and chosen["hardware"] == "virtio":
            add("-object", "iothread,id=disk-io", "-global", "virtio-blk-pci.iothread=disk-io")
        if chosen["secure_boot"]:
            edit("-machine", lambda value: value + ",smm=on")
        if chosen["max_cpus"]:
            edit("-smp", lambda value: f"{value},maxcpus={max(int(value), chosen['max_cpus'])}")
        if chosen["network"] == "isolated":
            edit("-netdev", lambda value: value + ",restrict=on")
        if chosen["ai"] or chosen["secrets"]:
            edit("-netdev", lambda value: value + forward(agent_dir / "model.sock"))
        if chosen["private_network"]:
            add(*card(chosen["private_network"], self.dir.parent.name, agent_dir))
        if chosen["rng"]:
            add("-object", "rng-random,id=rng0,filename=/dev/urandom", "-device", "virtio-rng-pci,rng=rng0")
        if chosen["generation_id"] and x86:
            add("-device", "vmgenid,guid=auto,id=generation0")
        if chosen["balloon"]:
            # A guest that returns pages by itself would damage a checkpoint it shares memory with on older QEMU.
            reporting = "on" if can_protect_memory(command[0]) else "off"
            add("-device", f"virtio-balloon-pci,id=balloon0,free-page-reporting={reporting},deflate-on-oom=on")
        if chosen["gpu"] != "none":
            plain = chosen["hardware"] != "virtio" and chosen["gpu"] == "virtio"
            device = (
                "VGA" if plain else ("virtio-vga" if x86 else "virtio-gpu") + ("-gl" if chosen["gpu"] == "gl" else "")
            )
            device += "" if x86 else "-pci"
            add("-device", device)
            if chosen["hardware"] != "retro":  # those use the PS/2 keyboard and mouse every PC has
                add("-device", "qemu-xhci", "-device", "usb-tablet", "-device", "usb-kbd")
            if chosen["gpu"] == "gl":
                edit("-display", lambda _: "egl-headless")
        elif x86 and main_disk:
            add("-device", "VGA")  # some systems, Debian 13 among them, never start on a PC without a graphics adapter
        for address in chosen["pci_devices"]:
            add("-device", f"vfio-pci,host={address}")
        if chosen["watchdog"]:
            add("-device", "i6300esb", "-action", "watchdog=reset")
        if chosen["crash_notice"]:
            add("-device", "pvpanic-pci", "-action", "panic=pause")
        if chosen["shared_folder"]:
            workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
            add("-virtfs", f"local,path={workspace},mount_tag=workspace,security_model=mapped-xattr,readonly=on")
        if chosen["tpm"]:
            add("-chardev", f"socket,id=tpm-link,path={self._start_tpm()}")
            add("-tpmdev", "emulator,id=tpm0,chardev=tpm-link")
            add("-device", ("tpm-crb" if x86 else "tpm-tis-device") + ",tpmdev=tpm0")
        blockers = [name for name in NOT_BRANCHABLE if chosen[name]] + ["gpu gl"] * (chosen["gpu"] == "gl")
        return command, {"features": chosen, "branch_blockers": blockers}

    def _disc(self, chosen):
        from .images import Images  # images needs this module

        file = Images(DATA_DIR / "images").path(chosen["disc"])
        drive = f"file={file},format=raw,readonly=on,id=disc0"
        if self.arch.name == "x86_64":
            return ["-drive", drive + ",if=ide,index=2,media=cdrom", "-boot", "order=cd"]
        return ["-drive", drive + ",if=none", "-device", "virtio-scsi-pci", "-device", "scsi-cd,drive=disc0"]

    @staticmethod
    def _without_virtio(command, hardware):
        """Swap the fast virtual devices for real ones that any PC system has drivers for."""
        for index, item in enumerate(command):
            if ",if=virtio" in item:
                command[index] = item.replace(
                    ",if=virtio", ",if=ide" + (",media=cdrom" if "readonly=on" in item else "")
                )
            elif item.startswith("virtio-net-pci,"):
                command[index] = item.replace("virtio-net-pci", "e1000e" if hardware == "compatible" else "rtl8139")
        if hardware == "retro":
            machine = command.index("-machine") + 1
            command[machine] = command[machine].replace("q35", "pc")

    def _start_tpm(self):
        """Each guest has its own TPM state. The emulator exits when QEMU disconnects."""
        folder, link = self.dir / "tpm", self.dir / "tpm.sock"
        folder.mkdir(mode=0o700, exist_ok=True)
        link.unlink(missing_ok=True)
        with (self.dir / "tpm.log").open("ab") as log:
            process = subprocess.Popen(
                [
                    "swtpm",
                    "socket",
                    "--tpm2",
                    "--tpmstate",
                    f"dir={folder}",
                    "--ctrl",
                    f"type=unixio,path={link}",
                    "--terminate",
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        for _ in range(100):
            if link.exists():
                return link
            if process.poll() is not None:
                break
            time.sleep(0.02)
        process.kill()
        raise FeatureError(f"the TPM emulator did not start; see {self.dir / 'tpm.log'}")
