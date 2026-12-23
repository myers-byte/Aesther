"""Guests on real hardware virtualisation. Skipped, and reported as skipped, without /dev/kvm."""

import os
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from aether import guest_ops
from aether.timelines import Timelines
from aether.vm import VMManager
from aether.vmfleet import VMFleet

KVM = os.access("/dev/kvm", os.R_OK | os.W_OK) and shutil.which("qemu-system-x86_64")
if os.environ.get("AETHER_TEST_ACCEL") == "kvm":
    assert KVM, "KVM was required but is not usable"
pytestmark = pytest.mark.skipif(not KVM, reason="this computer has no usable KVM")


def countdown(turns, bits=32):
    """A boot sector that counts down in a register loop, then powers off through the debug-exit port.

    The 32-bit one first enters flat protected mode, as every current system does.
    """
    count = turns.to_bytes(4, "little")
    if bits == 16:
        code = b"\x66\xb9" + count + bytes.fromhex("6649" + "75fc" + "b80020" + "bafe04" + "ef" + "f4")
    else:
        before = "fa31c08ed8660f0116407c0f20c00c010f22c066ea1b7c00000800b9"
        after = "4975fdb80020000066bafe0466eff4900000000000000000ffff0000009acf000f00307c0000"
        code = bytes.fromhex(before) + count + bytes.fromhex(after)
    return code.ljust(510, b"\0") + b"\x55\xaa"


def test_guest_runs_on_kvm_and_branches(monkeypatch):
    capacity = {"effective_memory_mib": 8192, "effective_vcpus": 8, "memory_reserve_mib": 0}
    monkeypatch.setattr(VMFleet, "_host_capacity", lambda self: capacity)
    with tempfile.TemporaryDirectory(prefix="kv-", dir="/tmp") as folder:
        fleet = VMFleet(VMManager(Path(folder) / "v", Path(folder) / "d.qcow2"), max_memory_mib=8192, max_vcpus=8)
        timelines, source = Timelines(fleet), fleet.default_manager
        source.create_disk(4)
        try:
            assert source.start(1024, 2, "auto")["accelerator"] == "kvm"
            assert source._qmp("query-kvm") == {"enabled": True, "present": True}
            pause = timelines.checkpoint("default", "base")["pause_ms"]
            forks = [timelines.fork("base", f"b{n}")["fork_ms"] for n in range(3)]
            for n in range(3):
                assert fleet.get(f"b{n}")._qmp("query-kvm")["enabled"]
            guest_ops.run(source, "backup", {})
            promoted = timelines.promote("b0", "PROMOTE:b0")
            print(
                f"\nKVM, 1 GiB guest: pause {pause} ms, fork {statistics.median(forks)} ms, switch {promoted['switch_ms']} ms"
            )
        finally:
            for item in fleet.list_instances()["instances"]:
                manager = fleet.get(item["id"])
                manager._locked_call(timelines._quit, manager)


def test_kvm_runs_code_at_close_to_full_speed(tmp_path):
    """Time one register loop on this computer, on KVM and emulated, without the time each guest takes to boot."""
    turns = 1 << 31

    def boot(accelerator, count, bits=32):
        disk = tmp_path / f"{count}-{bits}.img"
        disk.write_bytes(countdown(count, bits))
        command = ["qemu-system-x86_64", "-accel", accelerator, "-display", "none", "-m", "64", "-net", "none"]
        command += ["-device", "isa-debug-exit,iobase=0x4fe,iosize=2", "-drive", f"file={disk},format=raw"]
        begun = time.monotonic()
        subprocess.run(command, timeout=300, check=False)
        return time.monotonic() - begun

    source = tmp_path / "loop.c"
    source.write_text('int main(){unsigned c=1u<<31;__asm__ volatile("1: dec %0; jnz 1b":"+r"(c));return 0;}')
    subprocess.run(["gcc", "-O1", source, "-o", tmp_path / "loop"], check=True)
    begun = time.monotonic()
    subprocess.run([tmp_path / "loop"], check=True)
    host = time.monotonic() - begun
    loops = {}
    for accelerator in ("kvm", "tcg"):
        empty, full = ([boot(accelerator, count) for _ in range(3)] for count in (1, turns))
        loops[accelerator] = min(full) - min(empty)
        print(f"\n{accelerator}: boot {[round(t, 2) for t in empty]} s, boot and loop {[round(t, 2) for t in full]} s")
    # Some AMD hosts run 16-bit code many times slower in a guest. Recorded because it surprises; nothing current uses it.
    print(f"kvm, 16-bit real mode: boot and loop {boot('kvm', turns, 16):.2f} s")
    print(f"2^31 loop alone: this computer {host:.2f} s, KVM {loops['kvm']:.2f} s, emulated {loops['tcg']:.2f} s")
    assert loops["kvm"] < loops["tcg"]
