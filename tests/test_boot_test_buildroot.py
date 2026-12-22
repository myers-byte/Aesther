import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from support import flat_source

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "boot-test-buildroot.py"
SPEC = importlib.util.spec_from_file_location("boot_test_buildroot", SCRIPT)
BOOT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT)


def test_rootfs_asset_check_requires_all_release_assets(tmp_path, monkeypatch):
    monkeypatch.setattr(BOOT.shutil, "which", lambda _: "/usr/sbin/debugfs")
    calls = []

    def fake_run(command, **kwargs):
        assert len(command) == 4
        assert command[0] == "/usr/sbin/debugfs"
        assert command[1] == "-R"
        assert command[-1] == str(tmp_path)
        calls.append(command[2])
        return SimpleNamespace(returncode=0, stdout="Inode: 12 Type: regular", stderr="")

    monkeypatch.setattr(BOOT.subprocess, "run", fake_run)
    assert BOOT.verify_rootfs_assets(tmp_path, required=True) is True
    assert len(calls) == len(BOOT.ROOTFS_ASSETS)


def test_rootfs_asset_check_fails_when_dashboard_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(BOOT.shutil, "which", lambda _: "/usr/sbin/debugfs")
    monkeypatch.setattr(
        BOOT.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="File not found by ext2_lookup", stderr=""),
    )
    with pytest.raises(SystemExit, match="missing required assets"):
        BOOT.verify_rootfs_assets(tmp_path, required=True)


def test_rootfs_asset_check_can_warn_when_debugfs_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(BOOT.shutil, "which", lambda _: None)
    assert BOOT.verify_rootfs_assets(tmp_path, required=False) is False
    with pytest.raises(SystemExit, match="debugfs is required"):
        BOOT.verify_rootfs_assets(tmp_path, required=True)


def test_tcg_boot_uses_qemu_supported_cpu_without_exposing_nested_virtualization():
    source = flat_source(SCRIPT)
    assert "module_blacklist=kvm,kvm_intel,kvm_amd" in source
    assert "modprobe.blacklist=kvm,kvm_intel,kvm_amd" in source
    assert '"-accel", "tcg", "-cpu", "max"' in source
    assert "earlycon=uart,io,0x3f8,115200" in source
    assert "+invtsc" not in source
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
    original_socket = BOOT.socket.socket
    try:
        BOOT.socket.socket = lambda *args, **kwargs: fake
        assert BOOT.qga_request("/tmp/qga.sock", "guest-ping") == {}
    finally:
        BOOT.socket.socket = original_socket
    assert fake.sent.endswith(b"\r\n")


def test_qga_boot_testers_ignore_protocol_greeting_and_use_crlf():
    iso = (SCRIPT.parent / "boot-test-iso.py").read_text(encoding="utf-8")
    arm = (SCRIPT.parent / "boot-test-buildroot-arm64.py").read_text(encoding="utf-8")
    assert 'b"\\r\\n"' in iso
    assert 'client.sendall(json.dumps(payload).encode("utf-8") + b"\\r\\n")' in arm
    assert 'b"\\\\r\\\\n"' not in arm
    assert "Ignore the QGA greeting" in arm
    assert "_read_qga_response(client, timeout=timeout)" in arm


def test_tcg_kernel_builder_isolated_and_preserves_production_rt_image():
    builder = (ROOT / "scripts" / "build-tcg-test-kernel.sh").read_text(encoding="utf-8")
    assert 'TCG_BUILD_DIR="$BUILDROOT/output/aether-tcg-kernel"' in builder
    assert 'make -C "$KERNEL_DIR" ARCH=x86_64 mrproper' in builder
    assert 'cp "$IMAGE_DIR/linux-rt.config" "$TCG_BUILD_DIR/.config"' in builder
    assert 'O="$TCG_BUILD_DIR"' in builder
    assert "grep -qx 'CONFIG_PREEMPT_RT=y'" in builder
    assert "grep -Eq '^CONFIG_KVM=(m|y)$'" in builder
    assert "--disable PREEMPT_RT --disable KVM --disable KVM_INTEL --disable KVM_AMD" in builder
    assert 'install -m 0644 "$TCG_IMAGE" "$IMAGE_DIR/bzImage.tcg"' in builder
    assert "production PREEMPT_RT/KVM bzImage remains unchanged" in builder
    assert builder.count('echo "PASS: isolated TCG acceptance kernel built') == 1


def test_tcg_kernel_builder_enforces_builtin_qemu_rootfs_and_serial_drivers():
    builder = (ROOT / "scripts" / "build-tcg-test-kernel.sh").read_text(encoding="utf-8")
    for option in (
        "BLOCK",
        "NET",
        "INET",
        "IPV6",
        "PCI",
        "VIRTIO",
        "VIRTIO_PCI",
        "VIRTIO_BLK",
        "VIRTIO_CONSOLE",
        "EXT4_FS",
        "UNIX",
        "INOTIFY_USER",
        "SIGNALFD",
        "TIMERFD",
        "EPOLL",
        "SYSFS",
        "PROC_FS",
        "TMPFS",
        "DEVTMPFS",
        "DEVTMPFS_MOUNT",
        "SERIAL_8250",
        "SERIAL_8250_CONSOLE",
    ):
        assert f"--enable {option}" in builder
        assert 'grep -qx "$option=y"' in builder


def test_os_workflow_builds_and_boots_the_separate_tcg_kernel():
    workflow = (ROOT / ".github" / "workflows" / "os-build.yml").read_text(encoding="utf-8")
    assert "bash scripts/build-tcg-test-kernel.sh" in workflow
    assert "scripts/boot-test-buildroot.py build/buildroot/output/images/bzImage.tcg" in workflow


def test_arm64_guest_build_keeps_guest_agent_without_nested_qemu_emulator():
    config = (ROOT / "os" / "buildroot-external" / "configs" / "aether_aarch64_defconfig").read_text(encoding="utf-8")
    assert "BR2_PACKAGE_QEMU=y" in config
    assert "BR2_PACKAGE_QEMU_GUEST_AGENT=y" in config
    assert "BR2_PACKAGE_QEMU_SYSTEM=y" not in config
    assert "BR2_PACKAGE_QEMU_CHOOSE_TARGETS=y" not in config
    assert "BR2_PACKAGE_QEMU_TARGET_AARCH64=y" not in config


def test_buildroot_boot_acceptance_retains_guest_agent_and_control_api_checks(monkeypatch):
    source = SCRIPT.read_text(encoding="utf-8")
    assert "def wait_for_guest_agent(" in source
    assert 'qga_request(socket_path, "guest-ping"' in source
    assert 'qga_request(socket_path, "guest-info"' in source
    assert "def verify_control_api(" in source
    assert "verify_control_api(agent_socket" in source

    wrapper = (ROOT / "os/buildroot-external/board/aether/rootfs-overlay/usr/bin/aether-control").read_text(
        encoding="utf-8"
    )
    service = (
        ROOT / "os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/aether-control.service"
    ).read_text(encoding="utf-8")
    security = (ROOT / "src/aether/security.py").read_text(encoding="utf-8")

    assert "export AETHER_API_HOST=127.0.0.1" in wrapper
    assert "Environment=AETHER_API_HOST=127.0.0.1" in service
    assert "AETHER_API_HOST=0.0.0.0" not in wrapper + service
    assert "AETHER_QEMU_GUEST_TEST" not in wrapper + service + security
    assert "AETHER_TLS_CERT" in security

    from aether.security import require_bind

    monkeypatch.setenv("AETHER_QEMU_GUEST_TEST", "1")
    monkeypatch.delenv("AETHER_ALLOW_REMOTE_BIND", raising=False)
    monkeypatch.delenv("AETHER_LOOPBACK_PUBLISHED_CONTAINER", raising=False)
    monkeypatch.delenv("AETHER_TLS_CERT", raising=False)
    monkeypatch.delenv("AETHER_TLS_KEY", raising=False)
    with pytest.raises(RuntimeError, match="AETHER_ALLOW_REMOTE_BIND"):
        require_bind("192.0.2.10", "guest-test-token")
    require_bind("127.0.0.1", None)
