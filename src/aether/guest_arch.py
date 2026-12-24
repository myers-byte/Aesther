"""Architecture profiles for locally managed QEMU guests.

A guest uses the host's own architecture by default, which is what KVM needs and
what software emulation runs fastest. ``AETHER_VM_ARCH`` selects another one.
"""

import os
import platform
import shutil
from dataclasses import dataclass
from pathlib import Path

from .config import DATA_DIR

ALIASES = {"amd64": "x86_64", "arm64": "aarch64", "armv8l": "aarch64"}


@dataclass(frozen=True)
class GuestArch:
    name: str
    machine: str
    console: str
    image_dir: str
    kernel_name: str

    @property
    def binary(self):
        return "qemu-system-" + self.name

    def qemu(self):
        return shutil.which(self.binary)

    def kvm_accessible(self):
        """KVM runs only guests of the host's own architecture."""
        return host_arch() == self.name and os.access("/dev/kvm", os.R_OK | os.W_OK)

    def machine_args(self, accelerator):
        args = ["-machine", self.machine, "-accel", accelerator]
        if self.name == "aarch64":
            # `virt` defaults to a 32-bit CPU. The implementation-defined pointer
            # authentication algorithm avoids a large software-emulation penalty.
            args += ["-cpu", "host" if accelerator == "kvm" else "max,pauth-impdef=on"]
        else:
            # QEMU's default x86 model hides AES, AVX and other instructions the CPU has.
            args += ["-cpu", "host" if accelerator == "kvm" else "max"]
            # The chipset has a watchdog of its own, which new Linux switches on. It cannot tell a paused or copied
            # guest from a stuck one, and stopped copies for good. Guests get theirs from the watchdog feature.
            args += ["-global", "ICH9-LPC.noreboot=on"]
        return args

    def firmware_args(self):
        """The Arm `virt` board has no built-in firmware, so disk boot needs UEFI."""
        if self.name != "aarch64":
            return []
        firmware = find_arm_firmware()
        return ["-bios", str(firmware)] if firmware else None

    @property
    def download_dir(self):
        return DATA_DIR / "images" / self.name

    def _image(self, variable, root, name):
        """An explicit setting wins, then a local build, then an image fetched with ``aether image``."""
        if os.environ.get(variable):
            return Path(os.environ[variable])
        built, downloaded = root / self.image_dir / name, self.download_dir / name
        return downloaded if downloaded.is_file() and not built.is_file() else built

    def kernel_path(self, root):
        return self._image("AETHER_KERNEL", root, self.kernel_name)

    def rootfs_path(self, root):
        return self._image("AETHER_ROOTFS", root, "rootfs.ext4")


PROFILES = {
    "x86_64": GuestArch("x86_64", "q35", "ttyS0", "build/buildroot/output/images", "bzImage"),
    "aarch64": GuestArch("aarch64", "virt", "ttyAMA0", "build/buildroot-arm64/output/images", "Image"),
}


def host_arch():
    machine = platform.machine().lower()
    return ALIASES.get(machine, machine)


def guest_arch():
    """Return the configured guest profile, or raise ``ValueError`` when unsupported."""
    requested = os.environ.get("AETHER_VM_ARCH", "").strip().lower() or host_arch()
    name = ALIASES.get(requested, requested)
    if name not in PROFILES:
        raise ValueError(f"unsupported guest architecture {requested!r}; use one of {', '.join(sorted(PROFILES))}")
    return PROFILES[name]


def find_arm_firmware():
    """Locate UEFI firmware from an override, the QEMU install, or a distribution package."""
    override = os.environ.get("AETHER_ARM_FIRMWARE")
    if override:
        return Path(override) if Path(override).is_file() else None
    candidates = []
    qemu = shutil.which("qemu-system-aarch64")
    if qemu:
        # Covers Termux, Homebrew and other relocated prefixes.
        candidates.append(Path(qemu).resolve().parent.parent / "share/qemu/edk2-aarch64-code.fd")
    candidates += [
        Path("/usr/share/qemu/edk2-aarch64-code.fd"),
        Path("/usr/share/qemu-efi-aarch64/QEMU_EFI.fd"),
        Path("/usr/share/AAVMF/AAVMF_CODE.fd"),
        Path("/usr/share/edk2/aarch64/QEMU_EFI.fd"),
    ]
    return next((path for path in candidates if path.is_file()), None)
