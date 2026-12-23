import subprocess
from pathlib import Path

import pytest

from aether.vm import VMManager
from aether.vmfleet import VMFleet, VMFleetError


def test_fleet_provisions_isolated_named_guests(tmp_path, monkeypatch):
    def fake_which(name):
        return "/usr/bin/qemu-img" if name == "qemu-img" else None

    real_run = subprocess.run

    def fake_run(command, **kwargs):
        if "qemu-img" not in command[0]:  # Python itself may run uname
            return real_run(command, **kwargs)
        disk = command[-2]
        with open(disk, "wb") as stream:
            stream.write(b"qcow2-fixture")
        return type("Completed", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr("aether.vm.shutil.which", fake_which)
    monkeypatch.setattr("aether.vm.subprocess.run", fake_run)
    default = VMManager(tmp_path / "vms", tmp_path / "default.qcow2")
    fleet = VMFleet(default, max_instances=3)

    created = fleet.create("build-agent", 8)
    assert created["created"] is True
    assert created["id"] == "build-agent"
    assert Path(created["cloud_init_dir"]).is_dir()
    assert (tmp_path / "vms" / "instances" / "build-agent" / "disk.qcow2").is_file()

    named = fleet.get("build-agent")
    assert named.status()["status"] == "stopped"
    monkeypatch.setenv("AETHER_VM_HOSTFWD_BUILD_AGENT", "2222:22")
    _, forwards = named._network_args()
    assert forwards == [{"host": "127.0.0.1", "host_port": 2222, "guest_port": 22}]
    inventory = fleet.list_instances()
    assert inventory["count"] == 2
    assert {item["id"] for item in inventory["instances"]} == {"default", "build-agent"}


def test_fleet_enforces_capacity_and_unique_ids(tmp_path, monkeypatch):
    monkeypatch.setattr("aether.vm.shutil.which", lambda _: "/usr/bin/qemu-img")

    def fake_run(command, **kwargs):
        with open(command[-2], "wb") as stream:
            stream.write(b"disk")

    monkeypatch.setattr("aether.vm.subprocess.run", fake_run)
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_instances=2)
    fleet.create("one", 4)
    with pytest.raises(VMFleetError, match="capacity"):
        fleet.create("two", 4)
    with pytest.raises(VMFleetError, match="already exists"):
        fleet.create("one", 4)


@pytest.mark.parametrize("vm_id", ["../escape", "Upper", "1bad", "has space", "a" * 32])
def test_fleet_rejects_unsafe_instance_ids(tmp_path, vm_id):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"))
    with pytest.raises(VMFleetError):
        fleet.validate_id(vm_id)


def test_fleet_rejects_symlinked_instance_directory(tmp_path):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"))
    outside = tmp_path / "outside"
    outside.mkdir()
    (fleet.root / "linked").symlink_to(outside, target_is_directory=True)
    with pytest.raises(VMFleetError, match="symbolic link"):
        fleet.get("linked")


def test_fleet_reconcile_reports_each_guest_without_autostart(tmp_path, monkeypatch):
    default = VMManager(tmp_path / "vms", tmp_path / "default.qcow2")
    fleet = VMFleet(default, max_instances=3)
    worker_path = fleet.root / "worker"
    worker_path.mkdir(mode=0o700)
    (worker_path / "state").mkdir(mode=0o700)
    monkeypatch.setattr(
        default, "reconcile", lambda: {"id": "default", "status": "stopped", "action": "stale_sockets_cleaned"}
    )
    worker = fleet.get("worker")
    monkeypatch.setattr(
        worker, "reconcile", lambda: {"id": "worker", "status": "stopped", "action": "stale_sockets_cleaned"}
    )
    monkeypatch.setattr(fleet, "get", lambda vm_id: worker if vm_id == "worker" else default)
    result = fleet.reconcile()
    assert result["summary"]["verified"] == 2
    assert result["autostart"] is False
    assert result["signals_sent"] is False


def _capacity(memory_mib=4096, vcpus=8):
    return {
        "effective_memory_mib": memory_mib,
        "effective_vcpus": vcpus,
        "memory_reserve_mib": 512,
    }


def test_admission_enforces_aggregate_memory_and_vcpu_budgets(tmp_path, monkeypatch):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_memory_mib=4096, max_vcpus=4)
    fleet.list_instances = lambda: {
        "instances": [
            {"id": "default", "status": "running", "memory_mib": 2048, "cpus": 2},
            {"id": "worker", "status": "stopped", "memory_mib": 0, "cpus": 0},
        ]
    }
    fleet._host_capacity = lambda: _capacity(8192, 8)
    with pytest.raises(VMFleetError, match="Fleet memory budget exceeded"):
        fleet._admit_start("worker", 3072, 1)
    with pytest.raises(VMFleetError, match="Fleet vCPU budget exceeded"):
        fleet._admit_start("worker", 1024, 3)
    fleet._admit_start("worker", 1024, 2)


def test_admission_fails_closed_on_unknown_or_unavailable_peer(tmp_path):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"))
    for status in ("unknown", "unavailable"):
        fleet.list_instances = lambda status=status: {
            "instances": [
                {"id": "default", "status": status, "memory_mib": 0, "cpus": 0},
                {"id": "worker", "status": "stopped", "memory_mib": 0, "cpus": 0},
            ]
        }
        fleet._host_capacity = lambda: _capacity()
        with pytest.raises(VMFleetError, match="unverified state"):
            fleet._admit_start("worker", 1024, 1)


def test_admission_enforces_incremental_host_and_cgroup_headroom(tmp_path):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_memory_mib=8192, max_vcpus=8)
    fleet.list_instances = lambda: {
        "instances": [
            {"id": "default", "status": "stopped", "memory_mib": 0, "cpus": 0},
        ]
    }
    fleet._host_capacity = lambda: _capacity(768, 8)
    with pytest.raises(VMFleetError, match="Host/cgroup memory headroom exceeded"):
        fleet._admit_start("default", 1024, 1)


def test_admission_does_not_double_count_the_restarting_guest(tmp_path):
    fleet = VMFleet(VMManager(tmp_path / "vms", tmp_path / "default.qcow2"), max_memory_mib=4096, max_vcpus=4)
    fleet.list_instances = lambda: {
        "instances": [
            {"id": "default", "status": "running", "memory_mib": 2048, "cpus": 2},
        ]
    }
    fleet._host_capacity = lambda: _capacity(4096, 4)
    fleet._admit_start("default", 2048, 2)


def test_external_managed_backend_allocations_share_fleet_budget(monkeypatch):
    from aether.vmfleet import VMFleet, VMFleetError

    fleet = VMFleet.__new__(VMFleet)
    fleet.max_memory_mib = 4096
    fleet.max_vcpus = 4
    monkeypatch.setattr(fleet, "list_instances", lambda: {"instances": []})
    monkeypatch.setattr(
        fleet,
        "_host_capacity",
        lambda: {
            "effective_memory_mib": 8192,
            "effective_vcpus": 8,
            "memory_reserve_mib": 1024,
        },
    )
    external = [{"id": "qemu-peer", "status": "running", "memory_mib": 2048, "cpus": 2}]
    fleet._admit_start("cloud-hypervisor", 2048, 2, external)
    with pytest.raises(VMFleetError, match="memory budget exceeded"):
        fleet._admit_start("cloud-hypervisor", 3072, 2, external)


def test_external_unknown_backend_blocks_fleet_admission(monkeypatch):
    from aether.vmfleet import VMFleet, VMFleetError

    fleet = VMFleet.__new__(VMFleet)
    fleet.max_memory_mib = 4096
    fleet.max_vcpus = 4
    monkeypatch.setattr(fleet, "list_instances", lambda: {"instances": []})
    monkeypatch.setattr(
        fleet,
        "_host_capacity",
        lambda: {
            "effective_memory_mib": 8192,
            "effective_vcpus": 8,
            "memory_reserve_mib": 1024,
        },
    )
    with pytest.raises(VMFleetError, match="external backend"):
        fleet._admit_start("qemu-default", 512, 1, [{"id": "cloud-hypervisor", "status": "unknown"}])


def test_start_external_runs_admission_and_launch_inside_shared_fleet_lock(tmp_path, monkeypatch):
    from aether.vmfleet import VMFleet

    fleet = VMFleet.__new__(VMFleet)
    fleet.root = tmp_path
    observed = []
    monkeypatch.setattr(
        fleet,
        "_admit_start",
        lambda backend, memory, cpus, external=(): observed.append((backend, memory, cpus, external)),
    )

    class ManagedBackend:
        def start(self, memory_mib, cpus):
            observed.append(("launch", memory_mib, cpus))
            return {"status": "running"}

    result = fleet.start_external(
        "cloud-hypervisor", ManagedBackend(), 1024, 2, [{"id": "cloud-hypervisor", "status": "stopped"}]
    )
    assert result["status"] == "running"
    assert observed[0][0:3] == ("cloud-hypervisor", 1024, 2)
    assert observed[1] == ("launch", 1024, 2)
    assert (tmp_path / ".fleet.lock").is_file()
