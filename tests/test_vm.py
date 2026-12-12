import pytest
from aether.vm import VMManager,VMError
def test_preflight_without_qemu(tmp_path,monkeypatch):
    monkeypatch.setattr("aether.vm.shutil.which",lambda _:None)
    data=VMManager(tmp_path/"vms",tmp_path/"disk.qcow2").preflight()
    assert data["qemu"] is None and not data["ready_for_tcg"]
def test_disk_size_is_bounded(tmp_path):
    with pytest.raises(VMError): VMManager(tmp_path/"vms",tmp_path/"disk.qcow2").create_disk(1)
def test_vm_id_is_fixed(tmp_path):
    with pytest.raises(VMError): VMManager(tmp_path/"vms",tmp_path/"disk.qcow2")._paths("../escape")

def test_wait_for_exit_requires_exact_process_to_disappear(tmp_path,monkeypatch):
    manager=VMManager(tmp_path/"vms",tmp_path/"disk.qcow2")
    monkeypatch.setattr(manager,"_proc_info",lambda pid:("123","S"))
    assert manager._wait_for_process_exit(77,"123",0) is False


def test_wait_for_exit_accepts_pid_reuse_or_zombie(tmp_path,monkeypatch):
    manager=VMManager(tmp_path/"vms",tmp_path/"disk.qcow2")
    monkeypatch.setattr(manager,"_proc_info",lambda pid:("456","S"))
    assert manager._wait_for_process_exit(77,"123",0) is True
    monkeypatch.setattr(manager,"_proc_info",lambda pid:("123","Z"))
    assert manager._wait_for_process_exit(77,"123",0) is True

def test_snapshot_inventory_verifies_digest_and_qcow2_check(tmp_path, monkeypatch):
    import hashlib
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    snapshot = manager.vm_dir / "known-good.qcow2"
    snapshot.write_bytes(b"fixture-qcow2-payload")
    digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    snapshot.with_suffix(".qcow2.sha256").write_text(digest + "  known-good.qcow2\\n")
    monkeypatch.setattr("aether.vm.shutil.which", lambda _: "/bin/true")
    result = manager.list_snapshots()["snapshots"][0]
    assert result["sha256_valid"] is True
    assert result["qcow2_valid"] is True
    assert result["verified"] is True


def test_snapshot_inventory_rejects_tampered_digest(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    snapshot = manager.vm_dir / "tampered.qcow2"
    snapshot.write_bytes(b"tampered")
    snapshot.with_suffix(".qcow2.sha256").write_text("0" * 64 + "  tampered.qcow2\\n")
    monkeypatch.setattr("aether.vm.shutil.which", lambda _: "/bin/true")
    result = manager.list_snapshots()["snapshots"][0]
    assert result["sha256_valid"] is False
    assert result["verified"] is False
    assert result["verification"] == "invalid"

def test_launch_reaps_guest_if_lifecycle_state_cannot_be_written(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")

    class FakeProcess:
        pid = 4242
        terminated = False
        def poll(self):
            return None
        def terminate(self):
            self.terminated = True
        def wait(self, timeout=None):
            return 0

    process = FakeProcess()
    monkeypatch.setattr("aether.vm.subprocess.Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("12345", "S"))
    monkeypatch.setattr("aether.vm.time.sleep", lambda _: None)
    monkeypatch.setattr(manager, "_write", lambda state: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        manager._launch(["qemu-system-x86_64"], "tcg", 1024, 1,
                        tmp_path / "guest.qcow2", "disk")
    assert process.terminated is True
    assert not (manager.vm_dir / "default.qmp").exists()

def test_wait_for_exit_does_not_treat_inaccessible_process_as_exited(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    monkeypatch.setattr(manager, "_proc_info", lambda pid: (None, "UNKNOWN"))
    assert manager._wait_for_process_exit(77, "123", 0) is False
