"""Boot the microkernel and let its own programs try to break it."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "microkernel/target/aarch64-unknown-none-softfloat/release/aether-mk-kernel"
REQUIRED = os.environ.get("AETHER_REQUIRE_MICROKERNEL") == "1"


@pytest.mark.parametrize("cpu", ["cortex-a57", "max"])
@pytest.mark.parametrize("speed", [[], ["-icount", "shift=7", "-rtc", "clock=vm"]], ids=["normal", "slow-cpu"])
def test_microkernel_contains_hostile_programs(cpu, speed):
    qemu = shutil.which("qemu-system-aarch64")
    if not (qemu and IMAGE.is_file()):
        assert not REQUIRED, "the microkernel or QEMU is missing"
        pytest.skip("run microkernel/build.sh and install qemu-system-aarch64")
    command = [qemu, "-machine", "virt,gic-version=2", "-cpu", cpu, "-m", "128", "-nographic", "-nic", "none"]
    output = subprocess.run([*command, *speed, "-kernel", IMAGE], capture_output=True, text=True, timeout=120).stdout
    assert output.count("ok: stopped a task that") == 6, output
    for line in ("refused forged, widened", "20000 calls to a server", "revoked access is gone", "PASS: isolation"):
        assert line in output, output
    assert "FAIL" not in output and "KERNEL" not in output, output


@pytest.mark.parametrize("cpu", ["cortex-a57", "max"])
def test_drivers_work_and_survive_crashes(tmp_path, cpu):
    qemu = shutil.which("qemu-system-aarch64")
    if not (qemu and IMAGE.is_file()):
        assert not REQUIRED, "the microkernel or QEMU is missing"
        pytest.skip("run microkernel/build.sh and install qemu-system-aarch64")
    disk = tmp_path / "disk"
    disk.write_bytes(b"AETHER01".ljust(1 << 20, b"\0"))
    command = [qemu, "-machine", "virt,gic-version=2", "-cpu", cpu, "-m", "128", "-nographic", "-kernel", IMAGE]
    command += ["-global", "virtio-mmio.force-legacy=false", "-netdev", "user,id=n,restrict=on"]
    command += [
        "-drive",
        f"file={disk},if=none,id=d,format=raw",
        "-device",
        "virtio-blk-device,drive=d,bus=virtio-mmio-bus.0",
    ]
    command += ["-device", "virtio-net-device,netdev=n,bus=virtio-mmio-bus.8"]
    command += ["-device", "virtio-rng-device,bus=virtio-mmio-bus.16"]
    output = subprocess.run(command, capture_output=True, text=True, timeout=120).stdout
    for name in ("disk", "network", "random number", "clock"):
        assert f"ok: the {name} driver crashed and was restarted" in output, output
    assert output.count("the gateway answered a ping") == 2 and output.count("its alarm rang") == 2, output
    assert "sector 5 holds what was written before the crash" in output, output
    assert "PASS" in output and "FAIL" not in output, output
    # The host agrees about what reached the disk, and nothing else on it changed.
    content = disk.read_bytes()
    words = [(word + 1) * 0x9E3779B97F4A7C15 % 2**64 for word in range(64)]
    assert content[5 * 512 : 6 * 512] == b"".join(word.to_bytes(8, "little") for word in words)
    assert content[: 5 * 512] == b"AETHER01".ljust(5 * 512, b"\0") and not any(content[6 * 512 :])


def test_devices_that_share_a_page_are_not_used(tmp_path):
    """Protection works in pages, so a driver given a shared page could reach the other device."""
    qemu = shutil.which("qemu-system-aarch64")
    if not (qemu and IMAGE.is_file()):
        pytest.skip("run microkernel/build.sh and install qemu-system-aarch64")
    command = [qemu, "-machine", "virt,gic-version=2", "-cpu", "cortex-a57", "-m", "128", "-nographic", "-nic", "none"]
    command += ["-global", "virtio-mmio.force-legacy=false", "-kernel", IMAGE]
    command += [
        "-device",
        "virtio-rng-device,bus=virtio-mmio-bus.0",
        "-device",
        "virtio-balloon-device,bus=virtio-mmio-bus.1",
    ]
    output = subprocess.run(command, capture_output=True, text=True, timeout=120).stdout
    assert "random number" not in output and "PASS" in output, output
