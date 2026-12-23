"""Guest hardware options and live controls, checked by asking a real QEMU what it is running."""

import base64
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from aether import guest_features, guest_ops, slicing
from aether.guest_features import DEFAULTS, FeatureError, validate
from aether.timelines import TimelineError, Timelines
from aether.vm import VMError, VMManager
from aether.vmfleet import VMFleet

REQUIRED = os.environ.get("AETHER_REQUIRE_GUEST_FEATURES") == "1"


@pytest.fixture
def vm(monkeypatch):
    """A guest with a short path, stopped at the end."""
    monkeypatch.setenv("AETHER_VM_ARCH", "x86_64")
    if not (shutil.which("qemu-system-x86_64") and shutil.which("qemu-img")):
        assert not REQUIRED, "QEMU is missing"
        pytest.skip("QEMU is not installed")
    with tempfile.TemporaryDirectory(prefix="gf-", dir="/tmp") as folder:
        manager = VMManager(Path(folder) / "v", Path(folder) / "d.qcow2")
        yield manager
        Timelines._quit(manager)


def need(*tools):
    missing = [tool for tool in tools if not (shutil.which(tool) or Path(tool).exists())]
    if missing:
        assert not REQUIRED, f"missing {missing}"
        pytest.skip(f"missing {missing}")


def devices(vm):
    return {item["type"] for item in vm._qmp("qom-list", {"path": "/machine/peripheral-anon"})} | {
        item["type"] for item in vm._qmp("qom-list", {"path": "/machine/peripheral"})
    }


def monitor(vm, line):
    return vm._qmp("human-monitor-command", {"command-line": line})


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"unknown": 1},
        {"tpm": 1},
        {"gpu": "cuda"},
        {"gpu": True},
        {"cpu_percent": 1},
        {"cpu_percent": True},
        {"cpu_pins": [99999]},
        {"cpu_pins": "0"},
        {"max_cpus": 65},
        {"network": "bridge"},
    ],
)
def test_bad_choices_are_refused(changes):
    with pytest.raises(FeatureError):
        validate(changes)


def test_default_devices_and_a_changed_choice(vm):
    vm.create_disk(4)
    state = vm.start(512, 1, "tcg")
    assert state["features"] == DEFAULTS and state["branch_blockers"] == []
    present = devices(vm)
    for name in ("virtio-rng-pci", "virtio-balloon-pci", "vmgenid", "pvpanic-pci"):
        assert any(name in item for item in present), present
    assert [item["id"] for item in vm._qmp("query-iothreads")] == ["disk-io"]
    with pytest.raises(VMError, match="stop the guest"):
        vm.set_features({"rng": False})


def test_optional_devices_reach_a_running_guest(vm):
    vm.set_features({"watchdog": True, "shared_folder": True, "gpu": "virtio", "network": "isolated"})
    vm.create_disk(4)
    vm.start(512, 1, "tcg")
    present = devices(vm)
    for name in ("i6300esb", "virtio-9p-pci", "virtio-vga", "usb-tablet"):
        assert any(name in item for item in present), present
    assert "restrict=on" in monitor(vm, "info network")
    block = next(item["inserted"] for item in vm._qmp("query-block") if item["device"] == "virtio0")
    assert block["detect_zeroes"] == "unmap"


def test_trim_gives_space_back_to_the_host(vm):
    vm.create_disk(4)
    disk = Path(vm.start(512, 1, "tcg")["disk"])
    monitor(vm, 'qemu-io virtio0 "write -P 0x5a 0 32M"')
    monitor(vm, 'qemu-io virtio0 "flush"')
    full = disk.stat().st_blocks
    monitor(vm, 'qemu-io virtio0 "discard 0 32M"')
    monitor(vm, 'qemu-io virtio0 "flush"')
    assert disk.stat().st_blocks < full - 50_000  # 512-byte blocks


def test_secured_guest_has_tpm_secure_boot_and_an_encrypted_disk(vm):
    need("swtpm", guest_features._first(guest_features.OVMF_CODE) or "/no/ovmf")
    vm.set_features({"tpm": True, "secure_boot": True, "encrypted_disk": True})
    vm.create_disk(4)
    state = vm.start(512, 1, "tcg")
    assert vm._qmp("query-tpm")[0]["model"] == "tpm-crb"
    disk = next(item["inserted"] for item in vm._qmp("query-block") if item["device"] == "virtio0")
    assert disk["encrypted"] is True
    key = vm.features().key
    assert oct(key.stat().st_mode & 0o777) == "0o600" and key.read_text() not in json.dumps(state)
    assert key.read_text().encode() not in Path(f"/proc/{state['pid']}/cmdline").read_bytes()
    monitor(vm, 'qemu-io virtio0 "write -P 0xab 0 64k"')
    monitor(vm, 'qemu-io virtio0 "flush"')
    assert b"\xab" * 512 not in Path(state["disk"]).read_bytes()  # the data on the host is ciphertext
    with pytest.raises(VMError, match="not be encrypted"):
        guest_ops.run(vm, "backup", {})
    with pytest.raises(TimelineError, match="tpm, secure_boot, encrypted_disk"):
        Timelines(VMFleet(vm)).checkpoint("default", "nope")


def test_encryption_cannot_be_switched_after_the_disk_exists(vm):
    vm.create_disk(4)
    with pytest.raises(FeatureError, match="before creating the disk"):
        vm.set_features({"encrypted_disk": True})


def test_live_controls(vm):
    vm.set_features({"gpu": "virtio", "max_cpus": 3, "watchdog": True})
    vm.create_disk(4)
    vm.start(512, 1, "tcg")
    do = lambda operation, **data: guest_ops.run(vm, operation, data)  # noqa: E731
    assert base64.b64decode(do("screen")["png_base64"]).startswith(b"\x89PNG")
    events = [
        {"type": "move", "x": 100, "y": 200},
        {"type": "button", "button": "left", "down": True},
        {"type": "key", "key": "ret", "down": True},
    ]
    assert do("input", events=events)["sent"] == 3
    assert do("add-cpu")["cpus"] == 2 and do("add-cpu")["cpus"] == 3
    with pytest.raises(VMError, match="no room"):
        do("add-cpu")
    assert do("grow-disk", size_gib=6)["size_gib"] == 6
    with pytest.raises(VMError, match="only grow"):
        do("grow-disk", size_gib=5)
    do("limit-disk", mib_per_second=20, operations=500)
    disk = next(item["inserted"] for item in vm._qmp("query-block") if item["device"] == "virtio0")
    assert (disk["bps"], disk["iops"]) == (20 * 1024 * 1024, 500)
    assert do("cable", connected=False) == {"connected": False}  # its effect is checked in a real guest
    assert do("set-memory", memory_mib=256)["requested_mib"] == 256
    assert do("interrupt")["sent"]
    cpu = min(os.sched_getaffinity(0))
    assert all(pinned == [cpu] for pinned in do("set-cpu", cpu_pins=[cpu])["pinned"].values())
    with pytest.raises(TimelineError, match="added CPUs"):
        Timelines(VMFleet(vm)).checkpoint("default", "nope")


@pytest.mark.parametrize(
    ("operation", "data"),
    [
        ("input", {"events": []}),
        ("input", {"events": [{"type": "key", "key": "a b", "down": True}]}),
        ("input", {"events": [{"type": "move", "x": -1, "y": 0}]}),
        ("limit-disk", {"mib_per_second": "fast", "operations": 0}),
        ("cable", {"connected": 1}),
    ],
)
def test_live_controls_check_their_input(vm, operation, data):
    vm.create_disk(4)
    with pytest.raises(VMError, match="must be running"):
        guest_ops.run(vm, operation, data)
    vm.start(512, 1, "tcg")
    with pytest.raises(VMError):
        guest_ops.run(vm, operation, data)


def test_backups_copy_only_changes_and_restore_exactly(vm):
    need("qemu-io")
    vm.create_disk(4)
    vm.start(512, 1, "tcg")
    monitor(vm, 'qemu-io virtio0 "write -P 0x11 0 8M"')
    first = guest_ops.run(vm, "backup", {})
    monitor(vm, 'qemu-io virtio0 "write -P 0x22 64k 64k"')
    second = guest_ops.run(vm, "backup", {})
    monitor(vm, 'qemu-io virtio0 "write -P 0x33 0 8M"')  # after the backup, so it must not appear
    assert (first["kind"], second["kind"]) == ("full", "changes")
    assert second["bytes"] < first["bytes"] / 4

    def holds(path, pattern, where):
        command = ["qemu-io", "-r", "-f", "qcow2", "-c", f"read -P {pattern} {where}", path]
        output = subprocess.run(command, capture_output=True, text=True).stdout
        return "verification failed" not in output and "read" in output

    assert holds(second["file"], "0x22", "64k 64k") and holds(second["file"], "0x11", "128k 7M")
    assert holds(first["file"], "0x11", "0 8M")
    assert not holds(second["file"], "0x33", "0 64k")


def test_cpu_limits_need_a_delegated_group(tmp_path):
    outside = tmp_path / "cgroup"
    outside.write_text("0::/user.slice/session.scope\n")
    assert slicing.service_group(outside) is None
    with pytest.raises(FeatureError):
        validate({"cpu_percent": 4})


def test_cpu_limit_writes_the_kernel_interface(tmp_path, monkeypatch):
    group = tmp_path / "aether.service"
    group.mkdir()
    (group / "cgroup.controllers").write_text("cpu memory")
    monkeypatch.setattr(slicing, "service_group", lambda: group)
    assert slicing.limit("default", 123, 50) == "50000 100000"
    assert (group / "guest-default/cgroup.procs").read_text() == "123"
    assert slicing.limit("default", 123, 0) == "max 100000"
