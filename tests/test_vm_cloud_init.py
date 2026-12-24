import pytest

from aether.vm import VMError, VMManager


def test_vm_manager_attaches_read_only_cloud_init_seed(tmp_path, monkeypatch):
    source = tmp_path / "cloud-init"
    source.mkdir()
    (source / "user-data").write_text("#cloud-config\nusers: []\n", encoding="utf-8")
    seed = tmp_path / "seed.iso"
    monkeypatch.setenv("AETHER_CLOUD_INIT_DIR", str(source))
    monkeypatch.setenv("AETHER_CLOUD_INIT_OUTPUT", str(seed))
    monkeypatch.setattr("aether.vm.shutil.which", lambda name: "/usr/bin/" + name)

    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"qcow2")
    captured = {}

    def fake_launch(self, command, selected, memory, cpus, disk_path, mode, extra=None):
        captured["command"] = command
        return {"status": "running", "boot_mode": mode}

    monkeypatch.setattr(VMManager, "_launch_unlocked", fake_launch)
    result = VMManager(tmp_path / "vms", disk).start(accelerator="tcg")

    assert result["status"] == "running"
    assert seed.read_bytes()[0x8001:0x8006] == b"CD001" and b"users: []" in seed.read_bytes()
    drive_args = [captured["command"][i + 1] for i, item in enumerate(captured["command"][:-1]) if item == "-drive"]
    assert any(str(seed) in item and "readonly=on" in item and "if=virtio" in item for item in drive_args)


def test_vm_manager_rejects_missing_cloud_init_directory(tmp_path, monkeypatch):
    disk = tmp_path / "guest.qcow2"
    disk.write_bytes(b"qcow2")
    monkeypatch.setenv("AETHER_CLOUD_INIT_DIR", str(tmp_path / "missing"))
    monkeypatch.setattr("aether.vm.shutil.which", lambda name: "/usr/bin/" + name)
    with pytest.raises(VMError, match="existing directory"):
        VMManager(tmp_path / "vms", disk).start(accelerator="tcg")


def test_vm_fleet_cloud_init_uses_unique_per_instance_seed(tmp_path, monkeypatch):
    vm_base = tmp_path / "instances" / "worker-a"
    state = vm_base / "state"
    state.mkdir(parents=True)
    source = vm_base / "cloud-init"
    source.mkdir()
    (source / "user-data").write_text("#cloud-config\\nhostname: worker-a\\n", encoding="utf-8")
    monkeypatch.delenv("AETHER_CLOUD_INIT_DIR", raising=False)
    monkeypatch.delenv("AETHER_CLOUD_INIT_OUTPUT", raising=False)
    manager = VMManager(vm_dir=state, disk=vm_base / "disk.qcow2")
    args = manager._cloud_init_args()
    assert b"hostname: worker-a" in (state / "cloud-init-seed.iso").read_bytes()
    assert args[0] == "-drive"
    assert "readonly=on" in args[1]


def test_vm_fleet_rejects_shared_cloud_init_seed_to_prevent_identity_collisions(tmp_path, monkeypatch):
    vm_base = tmp_path / "instances" / "worker-a"
    state = vm_base / "state"
    state.mkdir(parents=True)
    shared = tmp_path / "shared-cloud-init"
    shared.mkdir()
    (shared / "user-data").write_text("#cloud-config\\n", encoding="utf-8")
    monkeypatch.setenv("AETHER_CLOUD_INIT_DIR", str(shared))
    manager = VMManager(vm_dir=state, disk=vm_base / "disk.qcow2")
    with pytest.raises(VMError, match="per-instance NoCloud input"):
        manager._cloud_init_args()
