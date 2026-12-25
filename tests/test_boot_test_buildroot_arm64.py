import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "boot-test-buildroot-arm64.py"
SPEC = importlib.util.spec_from_file_location("boot_test_buildroot_arm64", SCRIPT)
BOOT_TEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT_TEST)


def _fake_time(monkeypatch):
    clock = {"now": 0.0}
    fake = SimpleNamespace(
        monotonic=lambda: clock["now"],
        sleep=lambda seconds: clock.__setitem__("now", clock["now"] + seconds),
    )
    monkeypatch.setattr(BOOT_TEST, "time", fake)


def test_arm64_acceptance_requires_live_control_api_health(monkeypatch):
    calls = []

    def fake_request(path, command, arguments=None, timeout=5):
        calls.append((command, arguments))
        if command == "guest-exec":
            return {"pid": 42}
        if command == "guest-exec-status":
            return {"exited": True, "exitcode": 0}
        raise AssertionError(command)

    monkeypatch.setattr(BOOT_TEST, "qga_request", fake_request)
    BOOT_TEST.verify_control_api("/tmp/qga.sock", timeout=5)
    assert calls[0][0] == "guest-exec"
    assert calls[0][1]["path"] == "/usr/bin/python3"
    assert "socket.AF_INET" in calls[0][1]["arg"][1]
    assert "client.connect" in calls[0][1]["arg"][1]
    assert "GET /api/health HTTP/1.0" in calls[0][1]["arg"][1]
    assert calls[1] == ("guest-exec-status", {"pid": 42})


def test_arm64_acceptance_retries_until_api_is_ready(monkeypatch):
    _fake_time(monkeypatch)
    statuses = iter(
        [
            {"exited": True, "exitcode": 1, "err-data": "connection refused"},
            {"exited": True, "exitcode": 0},
        ]
    )
    pids = iter([41, 42])

    def fake_request(path, command, arguments=None, timeout=5):
        if command == "guest-exec":
            return {"pid": next(pids)}
        if command == "guest-exec-status":
            return next(statuses)
        raise AssertionError(command)

    monkeypatch.setattr(BOOT_TEST, "qga_request", fake_request)
    BOOT_TEST.verify_control_api("/tmp/qga.sock", timeout=3)


def test_arm64_acceptance_fails_closed_when_control_api_never_becomes_ready(monkeypatch):
    _fake_time(monkeypatch)

    def fake_request(path, command, arguments=None, timeout=5):
        if command == "guest-exec":
            return {"pid": 7}
        return {"exited": True, "exitcode": 1, "err-data": "connection refused"}

    monkeypatch.setattr(BOOT_TEST, "qga_request", fake_request)
    with pytest.raises(TimeoutError, match="AETHER API health probe did not become ready"):
        BOOT_TEST.verify_control_api("/tmp/qga.sock", timeout=2)


def test_arm64_api_failure_collects_service_journal_and_import_evidence():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "def guest_diagnostics(socket_path):" in source
    assert '"journal", "/usr/bin/journalctl"' in source
    assert '"systemd", "/usr/bin/systemctl"' in source
    assert '"python_import", "/usr/bin/python3"' in source
    assert "Guest service diagnostics:" in source


def test_arm64_rootfs_requires_both_operator_surfaces():
    assert "/usr/share/aether/ui/index.html" in BOOT_TEST.ASSETS
    assert "/usr/share/aether/stochastica/index.html" in BOOT_TEST.ASSETS


def test_arm64_acceptance_does_not_accept_serial_banner_alone():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "verify_control_api(qga" in source
    assert "QGA guest-exec did not return a process identifier" in source
    assert "AETHER API health" in source
    assert "AETHER control plane at http://127.0.0.1:8787" not in source


def test_systemd_resolved_is_built_for_both_guest_architectures():
    root = Path(__file__).resolve().parents[1]
    for name in ("aether_aarch64_defconfig", "aether_x86_64_defconfig"):
        config = (root / "os" / "buildroot-external" / "configs" / name).read_text(encoding="utf-8")
        assert "BR2_PACKAGE_SYSTEMD=y" in config
        assert "BR2_PACKAGE_SYSTEMD_RESOLVED=y" in config


def test_buildroot_aether_package_selects_python_ssl_and_sqlite_runtime_modules():
    root = Path(__file__).resolve().parents[1]
    api = (root / "src" / "aether" / "api.py").read_text(encoding="utf-8")
    jobs = (root / "src" / "aether" / "jobs.py").read_text(encoding="utf-8")
    package_config = (root / "os" / "buildroot-external" / "package" / "aether-control" / "Config.in").read_text(
        encoding="utf-8"
    )
    assert "import ssl" in api
    assert "import sqlite3" in jobs
    assert "select BR2_PACKAGE_PYTHON3_SSL" in package_config
    assert "select BR2_PACKAGE_PYTHON3_SQLITE" in package_config
    for name in ("aether_aarch64_defconfig", "aether_x86_64_defconfig"):
        config = (root / "os" / "buildroot-external" / "configs" / name).read_text(encoding="utf-8")
        assert "BR2_PACKAGE_AETHER_CONTROL=y" in config


def test_guest_kernel_configs_enable_ipv4_for_loopback_control_api():
    root = Path(__file__).resolve().parents[1]
    for name in ("linux.config", "linux-aarch64.config"):
        config = (root / "os" / "buildroot-external" / "board" / "aether" / name).read_text(encoding="utf-8")
        assert "CONFIG_NET=y" in config
        assert "CONFIG_INET=y" in config
        assert "CONFIG_IPV6=y" in config


def test_aether_control_state_paths_exist_before_systemd_sandbox_starts():
    root = Path(__file__).resolve().parents[1]
    package = (root / "os" / "buildroot-external" / "package" / "aether-control" / "aether-control.mk").read_text(
        encoding="utf-8"
    )
    service = (
        root
        / "os"
        / "buildroot-external"
        / "board"
        / "aether"
        / "rootfs-overlay"
        / "etc"
        / "systemd"
        / "system"
        / "aether-control.service"
    ).read_text(encoding="utf-8")
    assert "$(TARGET_DIR)/var/lib/aether/build" in package
    assert "$(TARGET_DIR)/var/lib/aether/vms" in package
    assert "ProtectSystem=strict" in service
    assert "StateDirectory=aether\nReadWritePaths=-/var/log" in service


def test_arm64_build_fails_early_if_api_python_modules_are_missing():
    build = (Path(__file__).resolve().parents[1] / "scripts" / "build-os-arm64.sh").read_text(encoding="utf-8")
    assert "BR2_PACKAGE_AETHER_CONTROL=y" in build
    assert "BR2_PACKAGE_PYTHON3_SSL=y" in build
    assert "BR2_PACKAGE_PYTHON3_SQLITE=y" in build
