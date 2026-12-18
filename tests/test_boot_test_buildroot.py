import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "boot-test-buildroot.py"
SPEC = importlib.util.spec_from_file_location("boot_test_buildroot", SCRIPT)
BOOT_TEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT_TEST)


def test_rootfs_asset_check_requires_all_release_assets(tmp_path, monkeypatch):
    monkeypatch.setattr(BOOT_TEST.shutil, "which", lambda _: "/usr/sbin/debugfs")
    calls = []

    def fake_run(command, **kwargs):
        assert len(command) == 4
        assert command[0] == "/usr/sbin/debugfs"
        assert command[1] == "-R"
        assert command[-1] == str(tmp_path)
        calls.append(command[2])
        return SimpleNamespace(returncode=0, stdout="Inode: 12 Type: regular", stderr="")

    monkeypatch.setattr(BOOT_TEST.subprocess, "run", fake_run)
    assert BOOT_TEST.verify_rootfs_assets(tmp_path, required=True) is True
    assert len(calls) == len(BOOT_TEST.ROOTFS_ASSETS)


def test_rootfs_asset_check_fails_when_dashboard_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(BOOT_TEST.shutil, "which", lambda _: "/usr/sbin/debugfs")
    monkeypatch.setattr(
        BOOT_TEST.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout="File not found by ext2_lookup", stderr=""
        ),
    )
    with pytest.raises(SystemExit, match="missing required assets"):
        BOOT_TEST.verify_rootfs_assets(tmp_path, required=True)


def test_rootfs_asset_check_can_warn_when_debugfs_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(BOOT_TEST.shutil, "which", lambda _: None)
    assert BOOT_TEST.verify_rootfs_assets(tmp_path, required=False) is False
    with pytest.raises(SystemExit, match="debugfs is required"):
        BOOT_TEST.verify_rootfs_assets(tmp_path, required=True)


def test_tcg_boot_uses_qemu_supported_cpu_without_exposing_nested_virtualization():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "module_blacklist=kvm,kvm_intel,kvm_amd" in source
    assert "modprobe.blacklist=kvm,kvm_intel,kvm_amd" in source
    assert '"-accel", "tcg", "-cpu", "qemu64"' in source
    assert '"-cpu", "qemu64,+constant_tsc"' not in source
    assert '"-cpu", "max,+invtsc' not in source
    assert '"-m", "1024"' in source
    assert '" -cpu"' not in source
    assert '"-m, "' not in source


def test_qga_framing_uses_real_newline_delimiters():
    class FakeSocket:
        def __init__(self):
            self.sent = b""
        def settimeout(self, timeout):
            pass
        def connect(self, path):
            pass
        def sendall(self, data):
            self.sent += data
        def recv(self, size):
            return b'{"return": {}}\r\n'
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    fake = FakeSocket()
    original_socket = BOOT_TEST.socket.socket
    try:
        BOOT_TEST.socket.socket = lambda *args, **kwargs: fake
        assert BOOT_TEST.qga_request("/tmp/qga.sock", "guest-ping") == {}
    finally:
        BOOT_TEST.socket.socket = original_socket
    assert fake.sent.endswith(b"\r\n")


def test_qga_boot_testers_ignore_protocol_greeting_and_use_crlf():
    iso = (SCRIPT.parents[0] / "boot-test-iso.py").read_text(encoding="utf-8")
    arm = (SCRIPT.parents[0] / "boot-test-buildroot-arm64.py").read_text(encoding="utf-8")
    assert 'b"\\r\\n"' in iso
    assert 'client.sendall(json.dumps(payload).encode("utf-8") + b"\\r\\n")' in arm
    assert 'b"\\\\r\\\\n"' not in arm
    assert "Ignore the QGA greeting" in arm
    assert "_read_qga_response(client, timeout=5)" in arm


def test_tcg_kernel_builder_enables_builtin_boot_drivers_and_preserves_production_image():
    builder = (SCRIPT.parents[0] / "build-tcg-test-kernel.sh").read_text(encoding="utf-8")
    for option in (
        "BLOCK", "PCI", "VIRTIO", "VIRTIO_PCI", "VIRTIO_BLK",
        "VIRTIO_CONSOLE", "SERIAL_8250", "SERIAL_8250_CONSOLE", "EXT4_FS",
    ):
        assert f"--enable {option}" in builder
        assert f"CONFIG_{option}=y" in builder
    assert "--disable PREEMPT_RT --disable KVM" in builder
    assert "bzImage.tcg" in builder
    assert "RT_IMAGE_SHA_BEFORE" in builder and "RT_IMAGE_SHA_AFTER" in builder


def test_os_workflow_builds_and_boots_the_separate_tcg_kernel():
    workflow = (SCRIPT.parents[1] / ".github" / "workflows" / "os-build.yml").read_text(encoding="utf-8")
    assert "bash scripts/build-tcg-test-kernel.sh" in workflow
    assert "scripts/boot-test-buildroot.py build/buildroot/output/images/bzImage.tcg" in workflow
