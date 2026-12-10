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
