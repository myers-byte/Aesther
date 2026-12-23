"""Boot the Lattice hypervisor with several machines and check that none can hurt another."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILT = ROOT / "microkernel/target/aarch64-unknown-none-softfloat/release"
REQUIRED = os.environ.get("AETHER_REQUIRE_MICROKERNEL") == "1"
LINUX = os.environ.get("AETHER_LATTICE_LINUX")  # an AetherOS ARM64 kernel


@pytest.fixture(params=["cortex-a57", "neoverse-n1", "max"])
def boot(request, tmp_path):
    qemu = shutil.which("qemu-system-aarch64")
    if not (qemu and (BUILT / "aether-lattice").is_file()):
        assert not REQUIRED, "the hypervisor or QEMU is missing"
        pytest.skip("run microkernel/build.sh and install qemu-system-aarch64 and dtc")

    def run(kernel=None):
        command = [qemu, "-machine", "virt,virtualization=on,gic-version=2", "-cpu", request.param, "-m", "1024"]
        command += ["-nographic", "-nic", "none", "-kernel", str(BUILT / "aether-lattice")]
        if kernel:
            bundle = tmp_path / "bundle"
            pack = [sys.executable, ROOT / "microkernel/lattice/bundle.py", kernel, BUILT / "aether-lattice-guest"]
            subprocess.run([*pack, bundle], check=True)
            command += ["-device", f"loader,file={bundle},addr=0x48000000,force-raw=on"]
        output = subprocess.run(command, capture_output=True, text=True, timeout=240, stdin=subprocess.DEVNULL).stdout
        print(output)
        return output

    return run


def test_hostile_machines_are_contained_while_the_microkernel_runs(boot):
    output = boot()
    for line in (
        r"\(reads another machine\) ended: ReachedOutside\(0x60000000\)",
        r"\(writes the interrupt hardware\) ended: ReachedOutside\(0x8030000\)",
        r"\(asks firmware to power off\) ended: TurnedOff",
        r"\(takes all memory\) ended: ReachedOutside",
        r"\(never yields\) ended: Stopped",
        r"\] PASS: isolation, messaging, revocation",  # the whole microkernel, unchanged, as one machine
        r" 0 pages still in use",
    ):
        assert re.search(line, output), line
    assert output.rstrip().endswith("PASS: lattice") and "NOT EXPECTED" not in output


@pytest.mark.skipif(not LINUX, reason="set AETHER_LATTICE_LINUX to an ARM64 AetherOS kernel")
def test_a_running_linux_computer_forks_six_times(boot):
    output = boot(LINUX)
    assert output.count("saw the original data and changed 1 MiB") == 6
    assert "original: no copy changed my data" in output
    assert output.rstrip().endswith("PASS: lattice") and "WRONG" not in output
    forks = re.findall(r"forked into \d+ in (\d+) us, sharing (\d+) pages", output)
    copied = [int(count) for count in re.findall(r"\(linux\) ended: TurnedOff; \d+ pages used, (\d+) copied", output)]
    assert len(forks) == 6 and len(copied) == 7
    assert max(copied) < int(forks[0][1]) / 10  # copies hold their changes, not whole computers
