import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "boot-test-iso.py"
SPEC = importlib.util.spec_from_file_location("boot_test_iso", SCRIPT)
BOOT_TEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT_TEST)


def test_desktop_acceptance_uses_separate_bounded_guest_commands():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "def run_guest_command" in source
    assert "def _wait_guest_command" in source
    assert '"/usr/bin/systemctl"' in source
    assert '"/usr/bin/timeout"' in source
    assert '"--connect-timeout", "2", "--max-time", "5"' in source
    assert '"/usr/bin/pgrep"' in source
    assert '["-af", "[f]irefox"]' in source
    assert '["-lc",' not in source


def test_desktop_acceptance_requires_systemd_readiness_marker():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "def wait_for_serial_marker" in source
    assert 'wait_for_serial_marker(serial_log, "AETHER_DESKTOP_UI_READY"' in source


def test_guest_command_waits_for_qga_exit_and_reports_return_code(monkeypatch):
    calls = []

    def fake_qga(_socket_path, command, arguments=None, timeout=5):
        calls.append((command, arguments, timeout))
        if command == "guest-exec":
            return {"pid": 42}
        return {"exited": True, "exitcode": 0}

    monkeypatch.setattr(BOOT_TEST, "qga_request", fake_qga)
    status = BOOT_TEST.run_guest_command(
        Path("/tmp/qga.sock"), "/usr/bin/systemctl",
        ["is-active", "--quiet", "lightdm"], timeout=2,
    )
    assert status["exitcode"] == 0
    assert calls[0][0] == "guest-exec"
    assert calls[1][0] == "guest-exec-status"
    assert calls[1][1] == {"pid": 42}


def test_qemu_tcg_boot_uses_portable_machine_and_explicit_virtio_guest_agent():
    source = SCRIPT.read_text(encoding="utf-8")
    assert '"pc,accel={0}"' in source
    assert '"qemu64"' in source
    assert '"media=cdrom,if=ide,readonly=on"' in source
    assert '"order=d,strict=on"' in source
    assert '"virtio-serial-pci,id=aether-virtio-serial,max_ports=16"' in source
    assert '"virtserialport,bus=aether-virtio-serial.0,nr=1' in source
