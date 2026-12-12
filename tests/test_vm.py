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
