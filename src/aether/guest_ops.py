"""Changes to a running guest: screen, input, CPUs, memory, disk and network."""

import base64
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import slicing
from .vm import VMError

DISK = "virtio0"
BITMAP = "aether-backup"
MAX_EVENTS = 64
MIB = 1024 * 1024


def _number(data, name, low, high):
    value = data.get(name)
    if type(value) is not int or not low <= value <= high:
        raise VMError(f"{name} must be a whole number from {low} to {high}")
    return value


def screen(vm, data):
    """One frame of the guest's display as a PNG."""
    target = vm.vm_dir / "screen.png"
    try:
        vm._qmp("screendump", {"filename": str(target), "format": "png"}, timeout=10)
        return {"png_base64": base64.b64encode(target.read_bytes()).decode()}
    finally:
        target.unlink(missing_ok=True)


def _event(item):
    kind = item.get("type") if isinstance(item, dict) else None
    if kind == "key" and re.fullmatch(r"[a-z0-9_]{1,24}", str(item.get("key"))) and type(item.get("down")) is bool:
        return [{"type": "key", "data": {"down": item["down"], "key": {"type": "qcode", "data": item["key"]}}}]
    if kind == "move":
        places = [(axis, _number(item, axis, 0, 32767)) for axis in ("x", "y")]
        return [{"type": "abs", "data": {"axis": axis, "value": value}} for axis, value in places]
    buttons = ("left", "right", "middle", "wheel-up", "wheel-down")
    if kind == "button" and item.get("button") in buttons and type(item.get("down")) is bool:
        return [{"type": "btn", "data": {"down": item["down"], "button": item["button"]}}]
    raise VMError("an input event must be a key, a move or a button")


def send_input(vm, data):
    events = data.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS:
        raise VMError(f"events must list 1 to {MAX_EVENTS} items")
    vm._qmp("input-send-event", {"events": [part for item in events for part in _event(item)]})
    return {"sent": len(events)}


def set_memory(vm, data):
    """Shrink or regrow memory through the balloon; the guest decides how fast."""
    limit = vm.status()["memory_mib"]
    target = _number(data, "memory_mib", 128, limit)
    command = Path(f"/proc/{vm.status()['pid']}/cmdline").read_bytes()
    if b",share=off," in command and b",rom=off" not in command:
        raise VMError("this guest shares memory with a checkpoint; changing it needs QEMU 8.2 or later")
    vm._qmp("balloon", {"value": target * MIB})
    return {"requested_mib": target, "present_mib": vm._qmp("query-balloon")["actual"] // MIB}


def add_cpu(vm, data):
    free = [slot for slot in vm._qmp("query-hotpluggable-cpus") if "qom-path" not in slot]
    if not free:
        raise VMError("no room for more CPUs; raise max_cpus while the guest is stopped")
    slot = min(free, key=lambda item: json.dumps(item["props"], sort_keys=True))
    vm._qmp("device_add", {"driver": slot["type"], "id": f"cpu-{time.time_ns()}", **slot["props"]})
    blockers = [*vm.status().get("branch_blockers", []), "added CPUs"]
    vm._write({**vm._read(), "branch_blockers": sorted(set(blockers))})
    return {"cpus": len(vm._qmp("query-cpus-fast"))}


def grow_disk(vm, data):
    size = _number(data, "size_gib", 1, 65536) * 1024 * MIB
    info = next(item["inserted"]["image"] for item in vm._qmp("query-block") if item["device"] == DISK)
    if size <= info["virtual-size"]:
        raise VMError("a disk can only grow; choose a larger size")
    vm._qmp("block_resize", {"device": DISK, "size": size})
    return {"size_gib": size // (1024 * MIB), "note": "extend the partition and filesystem inside the guest"}


def limit_disk(vm, data):
    speed, operations = _number(data, "mib_per_second", 0, 100_000), _number(data, "operations", 0, 10_000_000)
    limits = dict.fromkeys(("bps_rd", "bps_wr", "iops_rd", "iops_wr"), 0)
    vm._qmp("block_set_io_throttle", {"device": DISK, **limits, "bps": speed * MIB, "iops": operations})
    return {"mib_per_second": speed, "operations": operations}


def set_cable(vm, data):
    if type(data.get("connected")) is not bool:
        raise VMError("connected must be true or false")
    vm._qmp("set_link", {"name": "net0", "up": data["connected"]})
    return {"connected": data["connected"]}


def interrupt(vm, data):
    """Send a non-maskable interrupt, which makes a hung kernel report where it is stuck."""
    vm._qmp("inject-nmi")
    return {"sent": True}


def set_cpu(vm, data):
    """Change CPU limits live: ``cpu_percent`` and, or, ``cpu_pins``."""
    from .guest_features import validate

    changes = {name: data[name] for name in ("cpu_percent", "cpu_pins") if name in data}
    validate(changes)
    return apply_cpu(vm, changes)


def apply_cpu(vm, chosen):
    result, pid = {}, vm.status()["pid"]
    if "cpu_percent" in chosen:
        name = vm.vm_dir.parent.name if vm.vm_dir.name == "state" else "default"
        result["cpu_max"] = slicing.limit(name, pid, chosen["cpu_percent"])
    if chosen.get("cpu_pins"):
        threads = [cpu["thread-id"] for cpu in vm._qmp("query-cpus-fast")]
        result["pinned"] = slicing.pin(threads, chosen["cpu_pins"])
    return result


def backup(vm, data):
    """Copy the running guest's disk. After the first time, only changed blocks are copied."""
    folder = vm.vm_dir / "disk-backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    device = next(item for item in vm._qmp("query-block") if item["device"] == DISK)
    if vm.status().get("features", {}).get("encrypted_disk"):
        raise VMError("live backups of encrypted disks are not supported, because the copy would not be encrypted")
    tracked = any(item.get("name") == BITMAP for item in device["inserted"].get("dirty-bitmaps", []))
    existing = sorted(folder.glob("*.qcow2"))
    full = not (tracked and existing)
    target = folder / f"{time.time_ns() // 1_000_000}-{'full' if full else 'changes'}.qcow2"
    job = {"job-id": "aether-backup", "device": DISK, "target": str(target), "format": "qcow2"}
    size = device["inserted"]["image"]["virtual-size"]
    if full:
        actions = [{"type": "block-dirty-bitmap-remove", "data": {"node": DISK, "name": BITMAP}}] if tracked else []
        actions += [
            {"type": "block-dirty-bitmap-add", "data": {"node": DISK, "name": BITMAP, "persistent": True}},
            {"type": "drive-backup", "data": {**job, "sync": "full"}},
        ]
        vm._qmp("transaction", {"actions": actions})
    else:
        create = ["qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", str(existing[-1]), str(target), str(size)]
        subprocess.run(create, check=True, capture_output=True, timeout=60)
        vm._qmp("drive-backup", {**job, "sync": "incremental", "bitmap": BITMAP, "mode": "existing"})
    deadline = time.monotonic() + 3600
    while any(item["device"] == "aether-backup" for item in vm._qmp("query-block-jobs")):
        if time.monotonic() > deadline:
            raise VMError("the disk backup did not finish within an hour")
        time.sleep(0.1)
    check = subprocess.run(
        [shutil.which("qemu-img"), "check", str(target)], capture_output=True, text=True, timeout=600
    )
    if check.returncode:
        raise VMError("the disk backup is damaged: " + (check.stderr or check.stdout)[-300:])
    return {"file": str(target), "kind": "full" if full else "changes", "bytes": target.stat().st_blocks * 512}


OPERATIONS = {
    "screen": screen,
    "input": send_input,
    "set-memory": set_memory,
    "add-cpu": add_cpu,
    "grow-disk": grow_disk,
    "limit-disk": limit_disk,
    "cable": set_cable,
    "interrupt": interrupt,
    "set-cpu": set_cpu,
    "backup": backup,
}


def run(vm, operation, data):
    def locked():
        if vm.status().get("status") != "running":
            raise VMError("the guest must be running")
        return OPERATIONS[operation](vm, data)

    return vm._locked_call(locked)
