import json
import os
import shutil

import pytest

from aether.vm import VMError, VMManager


def test_preflight_without_qemu(tmp_path, monkeypatch):
    monkeypatch.setattr("aether.vm.shutil.which", lambda _: None)
    data = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2").preflight()
    assert data["qemu"] is None and not data["ready_for_tcg"]


def test_disk_size_is_bounded(tmp_path):
    with pytest.raises(VMError):
        VMManager(tmp_path / "vms", tmp_path / "disk.qcow2").create_disk(1)


def test_vm_id_is_fixed(tmp_path):
    with pytest.raises(VMError):
        VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")._paths("../escape")


def test_wait_for_exit_requires_exact_process_to_disappear(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("123", "S"))
    assert manager._wait_for_process_exit(77, "123", 0) is False


def test_wait_for_exit_accepts_pid_reuse_or_zombie(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("456", "S"))
    assert manager._wait_for_process_exit(77, "123", 0) is True
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("123", "Z"))
    assert manager._wait_for_process_exit(77, "123", 0) is True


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
        manager._launch(["qemu-system-x86_64"], "tcg", 1024, 1, tmp_path / "guest.qcow2", "disk")
    assert process.terminated is True
    assert not (manager.vm_dir / "default.qmp").exists()


def test_wait_for_exit_does_not_treat_inaccessible_process_as_exited(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    monkeypatch.setattr(manager, "_proc_info", lambda pid: (None, "UNKNOWN"))
    assert manager._wait_for_process_exit(77, "123", 0) is False


def test_network_forwarding_binds_only_loopback_and_is_bounded(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    monkeypatch.setenv("AETHER_VM_HOSTFWD", "2222:22,8080:80")
    args, forwards = manager._network_args()
    assert args[0] == "-netdev"
    assert "hostfwd=tcp:127.0.0.1:2222-:22" in args[1]
    assert "hostfwd=tcp:127.0.0.1:8080-:80" in args[1]
    assert all(item["host"] == "127.0.0.1" for item in forwards)


@pytest.mark.parametrize(
    "value",
    ["22:22", "2222:22,2222:80", "70000:22", "2222:0", "2222:22," + ",".join(f"{3000 + i}:{80 + i}" for i in range(8))],
)
def test_network_forwarding_rejects_unsafe_or_invalid_entries(tmp_path, monkeypatch, value):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    monkeypatch.setenv("AETHER_VM_HOSTFWD", value)
    with pytest.raises(VMError):
        manager._network_args()


def test_inspect_reports_qmp_and_serial_state(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    monkeypatch.setattr(manager, "_read", lambda: {"status": "running", "pid": 123, "host_forwards": []})
    monkeypatch.setattr(manager, "serial_tail", lambda: {"available": True, "log": "boot"})
    monkeypatch.setattr(manager, "_qmp", lambda command: {"command": command})
    result = manager.inspect()
    assert result["qmp"]["available"] is True
    assert set(result["qmp"]["observations"]) == {"query-status", "query-cpus-fast", "query-block"}
    assert result["serial_log"]["log"] == "boot"


def test_guest_agent_socket_is_private_and_attached_to_qemu(tmp_path):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    args, socket_path = manager._guest_agent_args()
    assert manager.agent_dir.stat().st_mode & 0o777 == 0o700
    assert "-chardev" in args
    assert "server=on,wait=off" in args[1]
    assert "org.qemu.guest_agent.0" in args[-1]
    assert socket_path == str(manager.agent_dir / "agent.sock")


def test_guest_agent_probe_is_nonfatal_when_vm_is_stopped(tmp_path):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    result = manager.guest_agent("guest-info")
    assert result["available"] is False
    assert result["reason"] == "VM is not running"


def test_disk_boot_includes_guest_agent_virtio_serial_channel(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    manager.disk.write_bytes(b"disk-fixture")
    monkeypatch.setattr(manager, "_validate_resources", lambda *args: ("/usr/bin/qemu-system-x86_64", "tcg"))
    monkeypatch.setattr(manager, "_network_args", lambda: ([], []))
    captured = {}

    def launch(command, selected, memory, cpus, disk, boot_mode, extra=None):
        captured["command"] = command
        captured["extra"] = extra
        return {"status": "running"}

    monkeypatch.setattr(manager, "_launch_unlocked", launch)
    result = manager._start_unlocked(1024, 1, "tcg")
    assert result["status"] == "running"
    assert any("org.qemu.guest_agent.0" in item for item in captured["command"])
    assert "-no-user-config" in captured["command"]
    assert "-nodefaults" in captured["command"]
    assert captured["extra"]["guest_agent_socket"].endswith("guest-agent/agent.sock")


def test_reconcile_verifies_live_qmp_state_without_signalling(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    manager._write(
        {
            "id": "default",
            "status": "running",
            "pid": 123,
            "proc_start_ticks": "77",
            "qmp_socket": str(manager.vm_dir / "default.qmp"),
        }
    )
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("77", "S"))
    monkeypatch.setattr("aether.vm.os.kill", lambda pid, sig: None)
    calls = []
    monkeypatch.setattr(
        manager, "_qmp", lambda command: calls.append(command) or {"running": True, "status": "running"}
    )
    result = manager.reconcile()
    assert result["action"] == "verified"
    assert result["status"] == "running"
    assert calls == ["query-status"]
    assert json.loads((manager.vm_dir / "default.json").read_text())["reconciliation"] == "verified"


def test_reconcile_fails_closed_when_qmp_disagrees_with_persisted_state(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    manager._write({"id": "default", "status": "running", "pid": 123, "proc_start_ticks": "77"})
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("77", "S"))
    monkeypatch.setattr("aether.vm.os.kill", lambda pid, sig: None)
    monkeypatch.setattr(manager, "_qmp", lambda command: {"running": False, "status": "paused"})
    result = manager.reconcile()
    assert result["status"] == "unknown"
    assert result["action"] == "retained_fail_closed"
    assert json.loads((manager.vm_dir / "default.json").read_text())["pid"] == 123
    monkeypatch.setattr("aether.vm.os.kill", lambda pid, sig: None)
    assert manager.status()["status"] == "unknown"


def test_reconcile_recovers_unknown_only_after_identity_and_qmp_verification(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    manager._write({"id": "default", "status": "unknown", "pid": 123, "proc_start_ticks": "77"})
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("77", "S"))
    monkeypatch.setattr("aether.vm.os.kill", lambda pid, sig: None)
    monkeypatch.setattr(manager, "_qmp", lambda command: {"running": False, "status": "paused"})
    result = manager.reconcile()
    assert result["status"] == "paused"
    assert result["action"] == "verified"
    assert json.loads((manager.vm_dir / "default.json").read_text())["paused"] is True


def test_reconcile_marks_missing_process_stopped_and_cleans_owned_sockets(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    manager._write({"id": "default", "status": "running", "pid": 123, "proc_start_ticks": "77"})
    qmp = manager.vm_dir / "default.qmp"
    agent = manager.agent_dir / "agent.sock"
    qmp.write_text("stale")
    agent.write_text("stale")
    monkeypatch.setattr(manager, "_proc_info", lambda pid: (None, "MISSING"))
    result = manager.reconcile()
    assert result["status"] == "stopped"
    assert result["action"] == "stale_sockets_cleaned"
    assert not qmp.exists()
    assert not agent.exists()


def test_legacy_pid_recovery_requires_exact_guest_disk_in_qemu_command_line(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    manager._write({"id": "default", "status": "running", "pid": 4242, "disk": str(manager.disk)})
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("12345", "S"))
    original_read_bytes = __import__("pathlib").Path.read_bytes

    def fake_read_bytes(path):
        if str(path).endswith("/4242/cmdline"):
            return (
                b"qemu-system-x86_64\0-name\0aether-default\0-drive\0file="
                + str(manager.disk).encode()
                + b",if=virtio\0"
            )
        return original_read_bytes(path)

    monkeypatch.setattr("pathlib.Path.read_bytes", fake_read_bytes)
    monkeypatch.setattr("aether.vm.os.kill", lambda pid, sig: None)
    state = manager.status()
    assert state["status"] == "running"
    assert state["proc_start_ticks"] == "12345"


def test_legacy_pid_recovery_rejects_other_guest_disk(tmp_path, monkeypatch):
    manager = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2")
    manager._write({"id": "default", "status": "running", "pid": 4242, "disk": str(manager.disk)})
    monkeypatch.setattr(manager, "_proc_info", lambda pid: ("12345", "S"))
    original_read_bytes = __import__("pathlib").Path.read_bytes

    def fake_read_bytes(path):
        if str(path).endswith("/4242/cmdline"):
            return b"qemu-system-x86_64\0-name\0aether-default\0-drive\0file=/other/guest.qcow2,if=virtio\0"
        return original_read_bytes(path)

    monkeypatch.setattr("pathlib.Path.read_bytes", fake_read_bytes)
    state = manager.status()
    assert state["status"] == "stopped"
    assert state["pid"] is None


def test_long_folder_names_get_short_private_socket_paths(tmp_path, monkeypatch):
    """Termux's folders are long enough to push a branch's sockets past what Linux allows."""
    short = tmp_path / "t"
    short.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(short))
    deep = tmp_path / ("d" * 90)
    manager, again, other = VMManager(deep / "a", "d1"), VMManager(deep / "a", "d1"), VMManager(deep / "b", "d2")
    assert manager.agent_dir.is_relative_to(short) and manager.qmp_path.is_relative_to(short)
    assert manager.agent_dir == again.agent_dir != other.agent_dir
    for folder in (manager.agent_dir, manager.agent_dir.parent):
        assert folder.stat().st_mode & 0o777 == 0o700
    shutil.rmtree(manager.agent_dir.parent)
    manager.agent_dir.parent.symlink_to(tmp_path)
    with pytest.raises(VMError, match="symbolic link"):
        VMManager(deep / "a", "d1")


def test_start_waits_for_a_killed_guest_to_let_go_of_its_disk(tmp_path):
    vm, seen = VMManager(tmp_path / "vms", tmp_path / "disk.qcow2"), tmp_path / "seen"
    vm.vm_dir.mkdir(parents=True, exist_ok=True)
    script = f"""[ -f {seen} ] && exec sleep 30; touch {seen}; echo 'Failed to get "write" lock' >&2; exit 1"""
    started = vm._launch(["sh", "-c", script, "qemu"], "tcg", 512, 1, tmp_path / "disk.qcow2", "bios")
    try:
        assert started["status"] == "running"
    finally:
        os.kill(started["pid"], 9)
    seen.unlink()
    other = VMManager(tmp_path / "other", tmp_path / "disk.qcow2")
    other.vm_dir.mkdir(parents=True, exist_ok=True)
    with pytest.raises(VMError, match="exited during startup"):
        other._launch(["sh", "-c", "exit 1", "qemu"], "tcg", 512, 1, tmp_path / "disk.qcow2", "bios")
