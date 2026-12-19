import json
from pathlib import Path

import pytest

from aether.cloud_hypervisor import CloudHypervisorError, CloudHypervisorManager


class FakeProcess:
    pid = 4242
    returncode = None

    def poll(self):
        return None

    def terminate(self):
        self.returncode = 0

    def wait(self, timeout=None):
        self.returncode = 0
        return 0


def manager(tmp_path):
    return CloudHypervisorManager(
        tmp_path / "cloud-hypervisor",
        binary="/usr/bin/cloud-hypervisor",
        kernel="/images/vmlinux",
        rootfs="/images/rootfs.raw",
        startup_timeout=0.2,
    )


def test_start_creates_config_and_persists_verified_process(tmp_path, monkeypatch):
    import aether.cloud_hypervisor as module

    instance = manager(tmp_path)
    process = FakeProcess()
    calls = []
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    monkeypatch.setattr(Path, "is_char_device", lambda self: str(self) == "/dev/kvm")
    monkeypatch.setattr(module.os, "access", lambda *args: True)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(instance, "_wait_api", lambda proc: None)
    monkeypatch.setattr(instance, "_proc_start_ticks", lambda pid: 12345)
    monkeypatch.setattr(instance, "status", lambda: {"status": "running", "backend": "cloud-hypervisor"})
    def request(method, endpoint, payload=None):
        calls.append((method, endpoint, payload))
        return {}
    monkeypatch.setattr(instance, "_request", request)

    result = instance.start(memory_mib=1024, cpus=2)

    assert result["status"] == "running"
    state = json.loads(instance.state_path.read_text())
    assert state["pid"] == 4242
    assert state["proc_start_ticks"] == 12345
    assert state["memory_mib"] == 1024
    create = next(item for item in calls if item[1] == "/vm.create")
    assert create[2]["cpus"] == {"boot_vcpus": 2, "max_vcpus": 2}
    assert create[2]["memory"]["size"] == 1024 * 1024 * 1024
    assert create[2]["payload"]["kernel"] == "/images/vmlinux"
    assert calls[-1] == ("PUT", "/vm.boot", None)


def test_invalid_resources_and_missing_kvm_fail_closed(tmp_path, monkeypatch):
    import aether.cloud_hypervisor as module

    instance = manager(tmp_path)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    monkeypatch.setattr(Path, "is_char_device", lambda self: False)
    monkeypatch.setattr(module.os, "access", lambda *args: True)
    with pytest.raises(CloudHypervisorError, match="memory_mib"):
        instance._validate_inputs(128, 1)
    with pytest.raises(CloudHypervisorError, match="/dev/kvm"):
        instance._validate_inputs(1024, 1)


def test_status_fails_closed_when_process_identity_is_not_verified(tmp_path, monkeypatch):
    instance = manager(tmp_path)
    instance._write_state({"status": "running", "pid": 12, "proc_start_ticks": 99})
    monkeypatch.setattr(instance, "_identity", lambda state: False)
    result = instance.status()
    assert result["status"] == "unknown"
    assert "identity" in result["reason"]


def test_reconcile_marks_stopped_only_after_process_is_absent(tmp_path, monkeypatch):
    instance = manager(tmp_path)
    instance._write_state({"status": "running", "pid": 12, "proc_start_ticks": 99})
    monkeypatch.setattr(instance, "_identity", lambda state: False)
    monkeypatch.setattr(instance, "_proc_start_ticks", lambda pid: None)
    result = instance.reconcile()
    assert result["status"] == "stopped"
    assert result["action"] == "verified_stopped"
    assert json.loads(instance.state_path.read_text())["pid"] is None


def test_reconcile_retains_unknown_if_pid_exists_but_identity_differs(tmp_path, monkeypatch):
    instance = manager(tmp_path)
    instance._write_state({"status": "running", "pid": 12, "proc_start_ticks": 99})
    monkeypatch.setattr(instance, "_identity", lambda state: False)
    monkeypatch.setattr(instance, "_proc_start_ticks", lambda pid: 100)
    result = instance.reconcile()
    assert result["status"] == "unknown"
    assert result["action"] == "retained_fail_closed"


def test_pause_and_resume_require_verified_process_identity(tmp_path, monkeypatch):
    instance = manager(tmp_path)
    instance._write_state({"status": "running", "pid": 42, "proc_start_ticks": 77})
    monkeypatch.setattr(instance, "_identity", lambda state: True)
    calls = []
    monkeypatch.setattr(instance, "_request", lambda method, endpoint, payload=None: calls.append(endpoint) or {})
    monkeypatch.setattr(instance, "status", lambda: {"status": "paused" if calls[-1] == "/vm.pause" else "running"})
    assert instance.pause()["status"] == "paused"
    assert instance.resume()["status"] == "running"
    assert calls == ["/vm.pause", "/vm.resume"]


def test_start_refuses_to_launch_when_existing_process_identity_is_ambiguous(tmp_path, monkeypatch):
    instance = manager(tmp_path)
    instance._write_state({"status": "unknown", "pid": 99, "proc_start_ticks": 10})
    monkeypatch.setattr(instance, "_identity", lambda state: False)
    monkeypatch.setattr(instance, "_proc_start_ticks", lambda pid: 11)
    with pytest.raises(CloudHypervisorError, match="ambiguous"):
        instance.start(memory_mib=1024, cpus=1)


def test_preflight_requires_binary_kvm_kernel_and_rootfs(tmp_path, monkeypatch):
    import aether.cloud_hypervisor as module

    instance = manager(tmp_path)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    monkeypatch.setattr(Path, "is_char_device", lambda self: False)
    monkeypatch.setattr(module.os, "access", lambda *args: True)
    result = instance.preflight()
    assert result["ready"] is False
    assert result["checks"] == {
        "binary": True, "kvm": False, "kernel": True, "rootfs": True}
