import pytest

from aether.vm import VMManager
from aether.vmfleet import VMFleet, VMFleetError


def test_fleet_admission_rejects_memory_and_cpu_overcommit(tmp_path, monkeypatch):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"),
                    max_instances=4, max_memory_mib=4096, max_vcpus=4)
    fleet.list_instances = lambda: {"instances": [
        {"id": "default", "status": "running", "memory_mib": 3072, "cpus": 2}
    ]}
    with pytest.raises(VMFleetError, match="memory budget exceeded"):
        fleet._admit_start("worker", 2048, 1)
    with pytest.raises(VMFleetError, match="vCPU budget exceeded"):
        fleet._admit_start("worker", 512, 3)


def test_fleet_admission_serializes_start_and_accounts_for_existing_guests(tmp_path):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"),
                    max_instances=4, max_memory_mib=4096, max_vcpus=4)
    fleet.list_instances = lambda: {"instances": [
        {"id": "default", "status": "running", "memory_mib": 2048, "cpus": 2}
    ]}
    class FakeManager:
        calls = []
        def start(self, memory_mib, cpus, accelerator):
            self.calls.append((memory_mib, cpus, accelerator))
            return {"status": "running", "memory_mib": memory_mib, "cpus": cpus}
    manager = FakeManager()
    fleet.get = lambda vm_id: manager
    result = fleet.start("worker", 2048, 2, "tcg")
    assert result["status"] == "running"
    assert manager.calls == [(2048, 2, "tcg")]


def test_fleet_admission_ignores_target_existing_allocation_for_restart_check(tmp_path):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"),
                    max_instances=2, max_memory_mib=2048, max_vcpus=2)
    fleet.list_instances = lambda: {"instances": [
        {"id": "worker", "status": "running", "memory_mib": 2048, "cpus": 2}
    ]}
    fleet._admit_start("worker", 2048, 2)
