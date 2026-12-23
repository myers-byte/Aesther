"""Guests must run natively on the machine that hosts them, including ARM64 phones."""

import os
import subprocess
from pathlib import Path

import pytest

from aether import guest_arch
from aether.vm import VMError, VMManager

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def arm_host(monkeypatch):
    monkeypatch.delenv("AETHER_VM_ARCH", raising=False)
    monkeypatch.setattr(guest_arch.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(guest_arch.shutil, "which", lambda name: "/usr/bin/" + name)


def capture_launch(monkeypatch):
    seen = {}

    def launch(self, cmd, selected, memory, cpus, disk, mode, extra=None):
        seen.update(command=cmd, accelerator=selected)
        return {"status": "running"}

    monkeypatch.setattr(VMManager, "_launch_unlocked", launch)
    return seen


@pytest.mark.parametrize(
    ("machine", "expected"), [("x86_64", "x86_64"), ("AMD64", "x86_64"), ("arm64", "aarch64"), ("armv8l", "aarch64")]
)
def test_guest_defaults_to_the_host_architecture(monkeypatch, machine, expected):
    monkeypatch.delenv("AETHER_VM_ARCH", raising=False)
    monkeypatch.setattr(guest_arch.platform, "machine", lambda: machine)
    assert guest_arch.guest_arch().name == expected


def test_unsupported_architecture_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_VM_ARCH", "sparc")
    with pytest.raises(VMError, match="unsupported guest architecture"):
        VMManager(tmp_path / "vms", tmp_path / "disk.qcow2").preflight()


def test_arm_disk_boot_uses_uefi_and_a_64_bit_cpu(tmp_path, monkeypatch, arm_host):
    firmware = tmp_path / "QEMU_EFI.fd"
    firmware.write_bytes(b"uefi")
    monkeypatch.setenv("AETHER_ARM_FIRMWARE", str(firmware))
    disk = tmp_path / "disk.qcow2"
    disk.write_bytes(b"disk")
    seen = capture_launch(monkeypatch)
    VMManager(tmp_path / "vms", disk).start(1024, 2, "tcg")
    command = seen["command"]
    assert command[0].endswith("qemu-system-aarch64")
    assert command[command.index("-machine") + 1] == "virt"
    assert command[command.index("-cpu") + 1].startswith("max")
    assert command[command.index("-bios") + 1] == str(firmware)


def test_arm_disk_boot_without_firmware_is_refused(tmp_path, monkeypatch, arm_host):
    monkeypatch.setenv("AETHER_ARM_FIRMWARE", str(tmp_path / "missing.fd"))
    disk = tmp_path / "disk.qcow2"
    disk.write_bytes(b"disk")
    manager = VMManager(tmp_path / "vms", disk)
    assert manager.preflight()["firmware_ready"] is False
    with pytest.raises(VMError, match="UEFI firmware"):
        manager.start(1024, 1, "tcg")


def test_arm_kernel_boot_uses_the_arm_console(tmp_path, monkeypatch, arm_host):
    for name, variable in (("Image", "AETHER_KERNEL"), ("rootfs.ext4", "AETHER_ROOTFS")):
        (tmp_path / name).write_bytes(b"x")
        monkeypatch.setenv(variable, str(tmp_path / name))
    monkeypatch.setattr("aether.vm.subprocess.run", lambda *_, **__: None)
    seen = capture_launch(monkeypatch)
    VMManager(tmp_path / "vms", tmp_path / "disk.qcow2").start_aetheros(1024, 1, "tcg")
    assert "root=/dev/vda rootwait rw console=ttyAMA0" in seen["command"]
    assert "-bios" not in seen["command"]


def test_kvm_is_never_offered_for_a_foreign_architecture(monkeypatch):
    monkeypatch.setattr(guest_arch.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(guest_arch.os, "access", lambda *_: True)
    assert guest_arch.PROFILES["x86_64"].kvm_accessible() is True
    assert guest_arch.PROFILES["aarch64"].kvm_accessible() is False


def test_android_launcher_verifies_downloads_and_protects_the_token(tmp_path):
    """Run the real script against a local file:// release."""
    script = ROOT / "scripts/android-termux.sh"
    release = tmp_path / "releases/latest/download"
    release.mkdir(parents=True)
    (release / "aetheros-arm64-Image").write_bytes(b"kernel")
    raw = tmp_path / "rootfs.ext4"
    raw.write_bytes(b"rootfs")
    with (release / "aetheros-arm64-rootfs.ext4.gz").open("wb") as out:
        subprocess.run(["gzip", "-c", str(raw)], stdout=out, check=True)
    programs = [f"aether-{name}-arm64.elf" for name in ("microkernel", "lattice", "lattice-guest")]
    for name in programs:
        (release / name).write_bytes(name.encode())
    names = ["aetheros-arm64-Image", "aetheros-arm64-rootfs.ext4.gz", *programs]
    sums = subprocess.run(["sha256sum", *names], cwd=release, capture_output=True, text=True, check=True).stdout
    (release / "aetheros-arm64-SHA256SUMS").write_text(sums)

    home = tmp_path / "home"
    env = dict(os.environ, AETHER_HOME=str(home), AETHER_RELEASES=f"file://{tmp_path}/releases")

    def run(*command):
        return subprocess.run(["bash", str(script), *command], env=env, capture_output=True, text=True, check=False)

    assert run("image", str(release)).returncode == 0
    result = run("image")
    assert result.returncode == 0, result.stderr
    assert (home / "images/Image").read_bytes() == b"kernel"
    assert (home / "images/rootfs.ext4").read_bytes() == b"rootfs"
    assert all((home / "images" / name).read_bytes() == name.encode() for name in programs)

    older = "".join(line for line in sums.splitlines(True) if "elf" not in line)
    (release / "aetheros-arm64-SHA256SUMS").write_text(older)
    result = run("image")  # 0.5.0 has no hypervisor files
    assert result.returncode == 0 and "will be skipped" in result.stdout, result.stderr

    (release / "aetheros-arm64-Image").write_bytes(b"tampered")
    result = run("image")
    assert result.returncode != 0 and "checksum mismatch" in result.stderr
    assert (home / "images/Image").read_bytes() == b"kernel"
    assert "run setup first" in run("start").stderr and "run setup first" in run("test").stderr


@pytest.mark.parametrize("config", ["linux.config", "linux-aarch64.config"])
def test_kernel_configs_request_the_prerequisites_kconfig_would_otherwise_drop(config):
    lines = (ROOT / "os/buildroot-external/board/aether" / config).read_text().splitlines()
    required = {"PCI", "NETDEVICES", "NET_CORE", "PACKET", "FUSE_FS", "VIRTIO_PCI", "VIRTIO_NET", "VIRTIO_BLK"}
    assert not {name for name in required if f"CONFIG_{name}=y" not in lines}


@pytest.mark.parametrize("script", ["os/build-os.sh", "scripts/build-os-arm64.sh"])
def test_image_builds_fail_when_a_boot_driver_is_dropped(script):
    text = (ROOT / script).read_text()
    gate = text[text.index("for symbol in ") : text.index("done", text.index("for symbol in "))]
    assert all(name in gate for name in ("PCI", "VIRTIO_BLK", "VIRTIO_NET", "PACKET")) and "fail " in gate
