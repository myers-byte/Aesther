import pytest

from aether.vm import VMManager
from aether.vmfleet import VMFleet, VMFleetError

SAFE_HOST_CAPACITY = {
    "host_available_memory_mib": 16384,
    "cgroup_memory_headroom_mib": 16384,
    "memory_reserve_mib": 1024,
    "effective_memory_mib": 15360,
    "effective_vcpus": 16,
    "memory_source": "test",
}


def test_fleet_admission_rejects_memory_and_cpu_overcommit(tmp_path, monkeypatch):
    fleet = VMFleet(
        VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=4, max_memory_mib=4096, max_vcpus=4
    )
    fleet._host_capacity = lambda: dict(SAFE_HOST_CAPACITY)
    fleet.list_instances = lambda: {
        "instances": [{"id": "default", "status": "running", "memory_mib": 3072, "cpus": 2}]
    }
    with pytest.raises(VMFleetError, match="memory budget exceeded"):
        fleet._admit_start("worker", 2048, 1)
    with pytest.raises(VMFleetError, match="vCPU budget exceeded"):
        fleet._admit_start("worker", 512, 3)


def test_fleet_admission_serializes_start_and_accounts_for_existing_guests(tmp_path):
    fleet = VMFleet(
        VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=4, max_memory_mib=4096, max_vcpus=4
    )
    fleet._host_capacity = lambda: dict(SAFE_HOST_CAPACITY)
    fleet.list_instances = lambda: {
        "instances": [{"id": "default", "status": "running", "memory_mib": 2048, "cpus": 2}]
    }

    class FakeManager:
        def __init__(self):
            self.calls = []

        def start(self, memory_mib, cpus, accelerator):
            self.calls.append((memory_mib, cpus, accelerator))
            return {"status": "running", "memory_mib": memory_mib, "cpus": cpus}

    manager = FakeManager()
    fleet.get = lambda vm_id: manager
    result = fleet.start("worker", 2048, 2, "tcg")
    assert result["status"] == "running"
    assert manager.calls == [(2048, 2, "tcg")]


def test_fleet_admission_ignores_target_existing_allocation_for_restart_check(tmp_path):
    fleet = VMFleet(
        VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=2, max_memory_mib=2048, max_vcpus=2
    )
    fleet._host_capacity = lambda: dict(SAFE_HOST_CAPACITY)
    fleet.list_instances = lambda: {"instances": [{"id": "worker", "status": "running", "memory_mib": 2048, "cpus": 2}]}
    fleet._admit_start("worker", 2048, 2)


def test_concurrent_starts_cannot_double_spend_fleet_budget(tmp_path):
    import threading

    fleet = VMFleet(
        VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=4, max_memory_mib=3072, max_vcpus=4
    )
    fleet._host_capacity = lambda: dict(SAFE_HOST_CAPACITY)
    allocations = []
    allocation_lock = threading.Lock()

    def inventory():
        with allocation_lock:
            guests = list(allocations)
        return {"instances": [{"id": "default", "status": "running", "memory_mib": 2048, "cpus": 2}, *guests]}

    fleet.list_instances = inventory

    class FakeManager:
        def __init__(self, vm_id):
            self.vm_id = vm_id

        def start(self, memory_mib, cpus, accelerator):
            with allocation_lock:
                allocations.append({"id": self.vm_id, "status": "running", "memory_mib": memory_mib, "cpus": cpus})
            return {"status": "running", "id": self.vm_id}

    managers = {name: FakeManager(name) for name in ("worker-a", "worker-b")}
    fleet.get = lambda vm_id: managers[vm_id]
    barrier = threading.Barrier(2)
    outcomes = []

    def launch(vm_id):
        barrier.wait()
        try:
            outcomes.append((vm_id, "started", fleet.start(vm_id, 1024, 1, "tcg")))
        except VMFleetError as error:
            outcomes.append((vm_id, "rejected", str(error)))

    threads = [threading.Thread(target=launch, args=(name,)) for name in managers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert all(not thread.is_alive() for thread in threads)
    assert sorted(item[1] for item in outcomes) == ["rejected", "started"]
    assert len(allocations) == 1


def test_fleet_admission_fails_closed_on_unverified_guest_state(tmp_path):
    fleet = VMFleet(
        VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=4, max_memory_mib=4096, max_vcpus=4
    )
    fleet.list_instances = lambda: {
        "instances": [
            {"id": "default", "status": "stopped", "memory_mib": 0, "cpus": 0},
            {"id": "untrusted", "status": "unknown", "pid": 1234},
        ]
    }
    with pytest.raises(VMFleetError, match="unverified state"):
        fleet._admit_start("worker", 512, 1)


def test_dynamic_host_capacity_caps_configured_fleet_budget(tmp_path, monkeypatch):
    fleet = VMFleet(
        VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=3, max_memory_mib=8192, max_vcpus=16
    )
    monkeypatch.setattr(
        "aether.vmfleet.host_snapshot", lambda: {"memory_bytes": {"MemAvailable": 3 * 1024 * 1024 * 1024}}
    )
    monkeypatch.setattr(
        "aether.vmfleet.cgroup_snapshot",
        lambda: {
            "memory": {"limit_bytes": 4 * 1024 * 1024 * 1024, "current_bytes": 2 * 1024 * 1024 * 1024},
            "cpu": {"advisory_cpu_budget": 2},
        },
    )
    monkeypatch.setenv("AETHER_VM_HOST_MEMORY_RESERVE_MIB", "512")
    capacity = fleet._host_capacity()
    assert capacity["effective_memory_mib"] == 1536
    assert capacity["effective_vcpus"] == 2
    budget = fleet.list_instances()["resource_budget"]
    assert budget["max_memory_mib"] == 8192
    assert budget["available_memory_mib"] == 1536
    assert budget["max_vcpus"] == 2


def test_dynamic_host_capacity_rejects_memory_and_cpu_overcommit(tmp_path, monkeypatch):
    fleet = VMFleet(
        VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=3, max_memory_mib=8192, max_vcpus=16
    )
    monkeypatch.setattr(
        "aether.vmfleet.host_snapshot", lambda: {"memory_bytes": {"MemAvailable": 2 * 1024 * 1024 * 1024}}
    )
    monkeypatch.setattr(
        "aether.vmfleet.cgroup_snapshot",
        lambda: {
            "memory": {"limit_bytes": 3 * 1024 * 1024 * 1024, "current_bytes": 2 * 1024 * 1024 * 1024},
            "cpu": {"advisory_cpu_budget": 1},
        },
    )
    monkeypatch.setenv("AETHER_VM_HOST_MEMORY_RESERVE_MIB", "768")
    fleet.list_instances = lambda: {"instances": [{"id": "default", "status": "running", "memory_mib": 512, "cpus": 1}]}
    with pytest.raises(VMFleetError, match="Host/cgroup memory headroom"):
        fleet._admit_start("worker", 512, 1)

    monkeypatch.setattr(
        "aether.vmfleet.host_snapshot", lambda: {"memory_bytes": {"MemAvailable": 8 * 1024 * 1024 * 1024}}
    )
    monkeypatch.setattr(
        "aether.vmfleet.cgroup_snapshot",
        lambda: {"memory": {"limit_bytes": None, "current_bytes": None}, "cpu": {"advisory_cpu_budget": 1}},
    )
    fleet.list_instances = lambda: {"instances": [{"id": "default", "status": "running", "memory_mib": 512, "cpus": 1}]}
    with pytest.raises(VMFleetError, match="Effective host/cgroup CPU budget"):
        fleet._admit_start("worker", 512, 1)
