import pytest

from aether.vm import VMManager
from aether.vmfleet import VMFleet, VMFleetError


def test_fleet_provisions_isolated_named_guests(tmp_path, monkeypatch):
    def fake_which(name):
        return "/usr/bin/qemu-img" if name == "qemu-img" else None

    def fake_run(command, **kwargs):
        disk = command[-2]
        with open(disk, "wb") as stream:
            stream.write(b"qcow2-fixture")
        return type("Completed", (), {"returncode": 0})()

    monkeypatch.setattr("aether.vm.shutil.which", fake_which)
    monkeypatch.setattr("aether.vm.subprocess.run", fake_run)
    default = VMManager(tmp_path / "vms", tmp_path / "default.qcow2")
    fleet = VMFleet(default, max_instances=3)

    created = fleet.create("build-agent", 8)
    assert created["created"] is True
    assert created["id"] == "build-agent"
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
    monkeypatch.setattr(default, "reconcile", lambda: {
        "id":"default","status":"stopped","action":"stale_sockets_cleaned"})
    worker = fleet.get("worker")
    monkeypatch.setattr(worker, "reconcile", lambda: {
        "id":"worker","status":"stopped","action":"stale_sockets_cleaned"})
    monkeypatch.setattr(fleet, "get", lambda vm_id: worker if vm_id == "worker" else default)
    result = fleet.reconcile()
    assert result["summary"]["verified"] == 2
    assert result["autostart"] is False
    assert result["signals_sent"] is False
