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
@pytest.mark.parametrize("speed", [[], ["-icount", "shift=7"]], ids=["normal", "slow-cpu"])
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
