"""Bounded multi-instance fleet for the local QEMU VM backend.

Each named guest receives an isolated state directory and QCOW2 disk. The
legacy default VM remains in place and is exposed as the default fleet member.
"""

import fcntl
import os
import re

from .host import snapshot as host_snapshot
from .resources import snapshot as cgroup_snapshot
from .vm import VMError, VMManager


class VMFleetError(VMError):
    pass


class VMNotFoundError(VMFleetError):
    """The requested guest does not exist."""


class VMFleet:
    def __init__(self, default_manager, max_instances=8, max_memory_mib=None, max_vcpus=None):
        if type(max_instances) is not int or not 1 <= max_instances <= 64:
            raise VMFleetError("VM fleet limit must be between 1 and 64")
        self.default_manager = default_manager
        self.warden = None  # checks policies when there is one
        self.root = default_manager.vm_dir / "instances"
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_instances = max_instances
        self.max_memory_mib = (
            max_memory_mib
            if max_memory_mib is not None
            else int(os.environ.get("AETHER_VM_FLEET_MAX_MEMORY_MIB") or max(512, min(8192, self._memory_mib())))
        )
        self.max_vcpus = (
            max_vcpus
            if max_vcpus is not None
            else int(os.environ.get("AETHER_VM_FLEET_MAX_VCPUS", str(max(1, min(64, os.cpu_count() or 2)))))
        )
        if type(self.max_memory_mib) is not int or not 512 <= self.max_memory_mib <= 1048576:
            raise VMFleetError("Fleet memory budget must be between 512 and 1048576 MiB")
        if type(self.max_vcpus) is not int or not 1 <= self.max_vcpus <= 256:
            raise VMFleetError("Fleet vCPU budget must be between 1 and 256")

    @staticmethod
    def _memory_mib():
        """What this computer has. A phone has less than the usual limit."""
        try:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") >> 20
        except (OSError, ValueError):
            return 8192

    @staticmethod
    def validate_id(vm_id):
        if not isinstance(vm_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", vm_id):
            raise VMFleetError(
                "VM id must start with a lowercase letter and contain only lowercase letters, digits or hyphens (31 chars max)"
            )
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
            raise VMNotFoundError("VM instance does not exist: " + vm_id)
        network_env = "AETHER_VM_HOSTFWD_" + vm_id.upper().replace("-", "_")
        return VMManager(vm_dir=base / "state", disk=base / "disk.qcow2", network_forwards_env=network_env, name=vm_id)

    def reconcile(self):
        """Reconcile every known guest without autostarting or signalling processes."""
        lock_path = self.root / ".fleet.lock"
        outcomes = []
        with lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                managers = [("default", self.default_manager)]
                for directory in sorted(self.root.iterdir()):
                    if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", directory.name):
                        continue
                    if directory.is_symlink() or not directory.is_dir():
                        outcomes.append({"id": directory.name, "status": "unavailable", "action": "rejected_path"})
                        continue
                    try:
                        managers.append((directory.name, self.get(directory.name)))
                    except VMError as error:
                        outcomes.append(
                            {
                                "id": directory.name,
                                "status": "unavailable",
                                "action": "retained_fail_closed",
                                "reason": str(error),
                            }
                        )
                for vm_id, manager in managers:
                    try:
                        outcome = manager.reconcile()
                        outcome["id"] = vm_id
                        outcomes.append(outcome)
                    except VMError as error:
                        outcomes.append(
                            {"id": vm_id, "status": "unknown", "action": "retained_fail_closed", "reason": str(error)}
                        )
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        summary = {
            "verified": sum(item.get("action") in ("verified", "stale_sockets_cleaned") for item in outcomes),
            "fail_closed": sum(item.get("action") == "retained_fail_closed" for item in outcomes),
            "unavailable": sum(item.get("status") == "unavailable" for item in outcomes),
        }
        return {"instances": outcomes, "summary": summary, "autostart": False, "signals_sent": False}

    def _host_capacity(self):
        """Return conservative live memory and CPU ceilings from host and cgroup data."""
        host = host_snapshot()
        cgroup = cgroup_snapshot()
        memory = host.get("memory_bytes") or {}
        host_available = memory.get("MemAvailable")
        host_available_mib = int(host_available // (1024 * 1024)) if isinstance(host_available, int) else 0

        cgroup_memory = cgroup.get("memory") or {}
        limit_bytes = cgroup_memory.get("limit_bytes")
        current_bytes = cgroup_memory.get("current_bytes")
        if limit_bytes is not None:
            if not isinstance(current_bytes, int) or current_bytes < 0:
                cgroup_headroom_mib = 0
            else:
                cgroup_headroom_mib = max(0, int((limit_bytes - current_bytes) // (1024 * 1024)))
            available_before_reserve = min(host_available_mib, cgroup_headroom_mib)
            memory_source = "host_memavailable_and_cgroup_v2"
        else:
            cgroup_headroom_mib = None
            available_before_reserve = host_available_mib
            memory_source = "host_memavailable"
        reserve_mib = int(os.environ.get("AETHER_VM_HOST_MEMORY_RESERVE_MIB", "1024"))
        if not 0 <= reserve_mib <= 1048576:
            raise VMFleetError("Host memory reserve must be between 0 and 1048576 MiB")
        available_memory_mib = max(0, available_before_reserve - reserve_mib)

        cpu = cgroup.get("cpu") or {}
        effective_cpus = cpu.get("advisory_cpu_budget")
        if not isinstance(effective_cpus, int) or effective_cpus < 1:
            effective_cpus = max(1, int(os.cpu_count() or 1))
        return {
            "host_available_memory_mib": host_available_mib,
            "cgroup_memory_headroom_mib": cgroup_headroom_mib,
            "memory_reserve_mib": reserve_mib,
            "effective_memory_mib": available_memory_mib,
            "effective_vcpus": effective_cpus,
            "memory_source": memory_source,
        }

    def list_instances(self):
        items = []
        for vm_id, manager in [("default", self.default_manager)]:
            state = manager.status()
            items.append(
                {
                    "id": vm_id,
                    "status": state.get("status", "unknown"),
                    "pid": state.get("pid"),
                    "disk": state.get("disk", str(manager.disk)),
                    "accelerator": state.get("accelerator"),
                    "boot_mode": state.get("boot_mode"),
                    "memory_mib": state.get("memory_mib", 0),
                    "cpus": state.get("cpus", 0),
                }
            )
        for directory in sorted(self.root.iterdir()):
            if not directory.is_dir() or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", directory.name):
                continue
            try:
                manager = self.get(directory.name)
                state = manager.status()
                items.append(
                    {
                        "id": directory.name,
                        "status": state.get("status", "unknown"),
                        "pid": state.get("pid"),
                        "disk": state.get("disk", str(manager.disk)),
                        "accelerator": state.get("accelerator"),
                        "boot_mode": state.get("boot_mode"),
                        "memory_mib": state.get("memory_mib", 0),
                        "cpus": state.get("cpus", 0),
                    }
                )
            except VMError as error:
                items.append({"id": directory.name, "status": "unavailable", "error": str(error)})
        allocated_memory = sum(
            item.get("memory_mib", 0) for item in items if item.get("status") in ("running", "paused")
        )
        allocated_vcpus = sum(item.get("cpus", 0) for item in items if item.get("status") in ("running", "paused"))
        host_capacity = self._host_capacity()
        effective_vcpu_limit = min(self.max_vcpus, host_capacity["effective_vcpus"])
        policy_memory_remaining = max(0, self.max_memory_mib - allocated_memory)
        available_memory = min(policy_memory_remaining, host_capacity["effective_memory_mib"])
        return {
            "instances": items,
            "count": len(items),
            "max_instances": self.max_instances,
            "resource_budget": {
                "configured_max_memory_mib": self.max_memory_mib,
                "max_memory_mib": self.max_memory_mib,
                "allocated_memory_mib": allocated_memory,
                "available_memory_mib": available_memory,
                "host_capacity": host_capacity,
                "configured_max_vcpus": self.max_vcpus,
                "max_vcpus": effective_vcpu_limit,
                "allocated_vcpus": allocated_vcpus,
                "available_vcpus": max(0, effective_vcpu_limit - allocated_vcpus),
            },
        }

    def _admit_start(self, vm_id, memory_mib, cpus, external_allocations=()):
        if type(memory_mib) is not int or not 512 <= memory_mib <= 65536:
            raise VMFleetError("Memory must be 512–65536 MiB")
        if type(cpus) is not int or not 1 <= cpus <= 64:
            raise VMFleetError("CPU count must be 1–64")
        allocated_memory = 0
        allocated_vcpus = 0
        for item in self.list_instances()["instances"]:
            status = item.get("status")
            if item["id"] == vm_id:
                continue
            if status in ("unknown", "unavailable"):
                raise VMFleetError(
                    "Cannot safely admit a VM start while fleet member {} has unverified state".format(item["id"])
                )
            if status not in ("running", "paused"):
                continue
            allocated_memory += int(item.get("memory_mib") or 0)
            allocated_vcpus += int(item.get("cpus") or 0)
        for item in external_allocations:
            if item.get("id") == vm_id:
                continue
            status = item.get("status")
            if status in ("unknown", "unavailable"):
                raise VMFleetError(
                    "Cannot safely admit a VM start while external backend {} has unverified state".format(
                        item.get("id", "unknown")
                    )
                )
            if status in ("running", "paused"):
                allocated_memory += int(item.get("memory_mib") or 0)
                allocated_vcpus += int(item.get("cpus") or 0)
        if allocated_memory + memory_mib > self.max_memory_mib:
            raise VMFleetError(
                f"Fleet memory budget exceeded: requested {memory_mib} MiB with {allocated_memory} MiB already allocated (limit {self.max_memory_mib} MiB)"
            )
        if allocated_vcpus + cpus > self.max_vcpus:
            raise VMFleetError(
                f"Fleet vCPU budget exceeded: requested {cpus} with {allocated_vcpus} already allocated (limit {self.max_vcpus})"
            )
        capacity = self._host_capacity()
        effective_vcpu_limit = min(self.max_vcpus, capacity["effective_vcpus"])
        # MemAvailable and cgroup memory.current already include memory consumed
        # by currently running guests; compare only the incremental request here.
        if memory_mib > capacity["effective_memory_mib"]:
            raise VMFleetError(
                "Host/cgroup memory headroom exceeded: requested {} MiB; current safe additional headroom is {} MiB after a {} MiB host reserve".format(
                    memory_mib, capacity["effective_memory_mib"], capacity["memory_reserve_mib"]
                )
            )
        if allocated_vcpus + cpus > effective_vcpu_limit:
            raise VMFleetError(
                f"Effective host/cgroup CPU budget exceeded: requested {cpus} vCPUs with {allocated_vcpus} already allocated (effective limit {effective_vcpu_limit})"
            )

    def admit_external_start(self, backend_id, memory_mib, cpus, external_allocations=()):
        """Apply the same fleet and live-host admission policy to an external managed adapter."""
        if not isinstance(backend_id, str) or not backend_id:
            raise VMFleetError("external backend id is required")
        lock_path = self.root / ".fleet.lock"
        with lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                self._admit_start(backend_id, memory_mib, cpus, external_allocations)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def start_external(self, backend_id, manager, memory_mib, cpus, external_allocations=()):
        """Admit and start a managed non-QEMU backend under the fleet-wide lock."""
        if not isinstance(backend_id, str) or not backend_id:
            raise VMFleetError("external backend id is required")
        lock_path = self.root / ".fleet.lock"
        with lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                self._admit_start(backend_id, memory_mib, cpus, external_allocations)
                return manager.start(memory_mib=memory_mib, cpus=cpus)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _start(self, vm_id, memory_mib, cpus, accelerator, aetheros=False):
        vm_id = self.validate_id(vm_id)
        lock_path = self.root / ".fleet.lock"
        with lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                manager = self.get(vm_id)
                self._admit_start(vm_id, memory_mib, cpus)
                if self.warden:
                    self.warden.allow_start(vm_id, memory_mib, cpus)
                if aetheros:
                    return manager.start_aetheros(memory_mib, cpus, accelerator)
                return manager.start(memory_mib, cpus, accelerator)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def start(self, vm_id, memory_mib=2048, cpus=2, accelerator="auto"):
        return self._start(vm_id, memory_mib, cpus, accelerator, False)

    def start_aetheros(self, vm_id, memory_mib=2048, cpus=2, accelerator="auto"):
        return self._start(vm_id, memory_mib, cpus, accelerator, True)

    def create(self, vm_id, size_gib=16, image=None):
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
            current = (
                len([p for p in self.root.iterdir() if p.is_dir() and re.fullmatch(r"[a-z][a-z0-9-]{0,30}", p.name)])
                + 1
            )
            if current >= self.max_instances:
                raise VMFleetError(f"VM fleet capacity reached ({self.max_instances})")
            base = self.root / vm_id
            base.mkdir(mode=0o700)
            cloud_init_dir = base / "cloud-init"
            cloud_init_dir.mkdir(mode=0o700)
            try:
                manager = VMManager(vm_dir=base / "state", disk=base / "disk.qcow2", name=vm_id)
                result = manager.create_disk(size_gib, image)
                return {"id": vm_id, "status": "stopped", "cloud_init_dir": str(cloud_init_dir), **result}
            except Exception:
                # Keep failed provisioning visible for operator inspection; never
                # silently erase a partially created virtual disk.
                raise
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
