import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "boot-test-buildroot-arm64.py"
SPEC = importlib.util.spec_from_file_location("boot_test_buildroot_arm64", SCRIPT)
BOOT_TEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT_TEST)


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
    BOOT_TEST.verify_control_api("/tmp/qga.sock")
    assert calls[0][0] == "guest-exec"
    assert calls[0][1]["path"] == "/usr/bin/python3"
    assert "http://127.0.0.1:8787/api/health" in calls[0][1]["arg"][1]
    assert calls[1] == ("guest-exec-status", {"pid": 42})


def test_arm64_acceptance_fails_when_control_api_health_fails(monkeypatch):
    def fake_request(path, command, arguments=None, timeout=5):
        if command == "guest-exec":
            return {"pid": 7}
        return {"exited": True, "exitcode": 1, "err-data": "connection refused"}

    monkeypatch.setattr(BOOT_TEST, "qga_request", fake_request)
    try:
        BOOT_TEST.verify_control_api("/tmp/qga.sock")
    except RuntimeError as error:
        assert "AETHER API health probe failed" in str(error)
    else:
        raise AssertionError("ARM64 acceptance must reject an unhealthy API")


def test_arm64_rootfs_requires_both_operator_surfaces():
    assert "/usr/share/aether/index.html" in BOOT_TEST.ASSETS
    assert "/usr/share/aether/stochastica/index.html" in BOOT_TEST.ASSETS


def test_arm64_acceptance_does_not_accept_serial_banner_alone():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "verify_control_api(qga" in source
    assert "QGA guest-exec did not return a process identifier" in source
    assert "AETHER API health" in source



def test_systemd_resolved_is_built_for_both_guest_architectures():
    root = Path(__file__).resolve().parents[1]
    for name in ("aether_aarch64_defconfig", "aether_x86_64_defconfig"):
        config = (root / "os" / "buildroot-external" / "configs" / name).read_text(encoding="utf-8")
        assert "BR2_PACKAGE_SYSTEMD=y" in config
        assert "BR2_PACKAGE_SYSTEMD_RESOLVED=y" in config


def test_arm64_acceptance_requires_systemd_resolved_active(monkeypatch):
    calls = []

    def fake_request(path, command, arguments=None, timeout=5):
        calls.append((command, arguments))
        if command == "guest-exec":
            return {"pid": 84}
        if command == "guest-exec-status":
            return {"exited": True, "exitcode": 0, "out-data": "active"}
        raise AssertionError(command)

    monkeypatch.setattr(BOOT_TEST, 'qga_request', fake_request)
    BOOT_TEST.verify_systemd_resolved("/tmp/qga.sock")
    assert calls[0][0] == "guest-exec"
    assert calls[0][1]["path"] == "/usr/bin/systemctl"
    assert calls[0][1]["arg"] == ["is-active", "systemd-resolved"]
    assert calls[1] == ("guest-exec-status", {"pid": 84})


def test_arm64_acceptance_rejects_inactive_systemd_resolved(monkeypatch):
    def fake_request(path, command, arguments=None, timeout=5):
        if command == "guest-exec":
            return {"pid": 85}
        return {"exited": True, "exitcode": 3, "out-data": "failed"}

    monkeypatch.setattr(BOOT_TEST, 'qga_request', fake_request)
    try:
        BOOT_TEST.verify_systemd_resolved("/tmp/qga.sock")
    except RuntimeError as error:
        assert "systemd-resolved service is not active" in str(error)
    else:
        raise AssertionError("ARM64 acceptance must reject an inactive resolver")
