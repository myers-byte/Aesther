"""Bounded multi-instance fleet for the local QEMU VM backend.

Each named guest receives an isolated state directory and QCOW2 disk. The
legacy default VM remains in place and is exposed as the default fleet member.
"""
import fcntl
import re
from pathlib import Path

from .vm import VMManager, VMError


class VMFleetError(VMError):
    pass


class VMFleet:
    def __init__(self, default_manager, max_instances=8):
        if type(max_instances) is not int or not 1 <= max_instances <= 64:
            raise VMFleetError("VM fleet limit must be between 1 and 64")
        self.default_manager = default_manager
        self.root = default_manager.vm_dir / "instances"
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_instances = max_instances

    @staticmethod
    def validate_id(vm_id):
        if not isinstance(vm_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", vm_id):
            raise VMFleetError("VM id must start with a lowercase letter and contain only lowercase letters, digits or hyphens (31 chars max)")
        return vm_id

    def get(self, vm_id):
        vm_id = self.validate_id(vm_id)
        if vm_id == "default":
            return self.default_manager
        instance_path = self.root / vm_id
        if instance_path.is_symlink():
            raise VMFleetError("VM instance path must not be a symbolic link")
        base = instance_path.resolve()
        if base.parent != self.root.resolve():
            raise VMFleetError("VM instance path escapes fleet storage")
        if not base.is_dir():
            raise VMFleetError("VM instance does not exist: " + vm_id)
        network_env = "AETHER_VM_HOSTFWD_" + vm_id.upper().replace("-", "_")
        return VMManager(vm_dir=base / "state", disk=base / "disk.qcow2",
                         network_forwards_env=network_env)

    def list_instances(self):
        items = []
        for vm_id, manager in [("default", self.default_manager)]:
            state = manager.status()
            items.append({"id": vm_id, "status": state.get("status", "unknown"),
                          "pid": state.get("pid"), "disk": state.get("disk", str(manager.disk)),
                          "accelerator": state.get("accelerator"), "boot_mode": state.get("boot_mode")})
        for directory in sorted(self.root.iterdir()):
            if not directory.is_dir() or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", directory.name):
                continue
            try:
                manager = self.get(directory.name)
                state = manager.status()
                items.append({"id": directory.name, "status": state.get("status", "unknown"),
                              "pid": state.get("pid"), "disk": state.get("disk", str(manager.disk)),
                              "accelerator": state.get("accelerator"), "boot_mode": state.get("boot_mode")})
            except VMError as error:
                items.append({"id": directory.name, "status": "unavailable", "error": str(error)})
        return {"instances": items, "count": len(items), "max_instances": self.max_instances}

    def create(self, vm_id, size_gib=16):
        vm_id = self.validate_id(vm_id)
        if vm_id == "default":
            raise VMFleetError("The default VM already exists")
        if type(size_gib) is not int or not 4 <= size_gib <= 512:
            raise VMFleetError("Disk size must be an integer from 4 to 512 GiB")
        lock_path = self.root / ".fleet.lock"
        with lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            if (self.root / vm_id).exists():
                raise VMFleetError("VM instance already exists: " + vm_id)
            current = len([p for p in self.root.iterdir()
                           if p.is_dir() and re.fullmatch(r"[a-z][a-z0-9-]{0,30}", p.name)]) + 1
            if current >= self.max_instances:
                raise VMFleetError("VM fleet capacity reached ({0})".format(self.max_instances))
            base = self.root / vm_id
            base.mkdir(mode=0o700)
            try:
                manager = VMManager(vm_dir=base / "state", disk=base / "disk.qcow2")
                result = manager.create_disk(size_gib)
                return {"id": vm_id, "status": "stopped", **result}
            except Exception:
                # Keep failed provisioning visible for operator inspection; never
                # silently erase a partially created virtual disk.
                raise
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
