from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

from support import flat_source

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/boot-test-iso.py"
SPEC = spec_from_file_location("aether_boot_test_iso", SCRIPT)
BOOT = module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT)


def test_bios_command_uses_supported_ide_cdrom_and_qemu_cpu(tmp_path):
    args = SimpleNamespace(
        accel="tcg",
        firmware="bios",
        ovmf_code="/unused/OVMF_CODE_4M.fd",
        ovmf_vars="/unused/OVMF_VARS_4M.fd",
    )
    command = BOOT.build_qemu_command(
        "qemu-system-x86_64",
        tmp_path / "aether.iso",
        tmp_path / "qga.sock",
        tmp_path / "serial.log",
        tmp_path / "qemu.debug.log",
        args,
        tmp_path,
    )
    assert "pc,accel=tcg" in command
    assert command[command.index("-cpu") + 1] == "max"
    assert any("media=cdrom,if=ide,readonly=on" in item for item in command)
    assert command[command.index("-boot") + 1] == "order=d,strict=on"
    assert "virtio-serial-pci,id=aether-virtio-serial,max_ports=16" in command
    assert "virtserialport,bus=aether-virtio-serial.0,nr=1,chardev=qga0,name=org.qemu.guest_agent.0" in command
    assert not any("if=pflash" in item for item in command)


def test_uefi_command_uses_readonly_code_and_private_writable_vars(tmp_path):
    code = tmp_path / "OVMF_CODE_4M.fd"
    template = tmp_path / "OVMF_VARS_4M.fd"
    code.write_bytes(b"OVMF-CODE")
    template.write_bytes(b"OVMF-VARS-TEMPLATE")
    args = SimpleNamespace(
        accel="tcg",
        firmware="uefi",
        ovmf_code=str(code),
        ovmf_vars=str(template),
    )
    command = BOOT.build_qemu_command(
        "qemu-system-x86_64",
        tmp_path / "aether.iso",
        tmp_path / "qga.sock",
        tmp_path / "serial.log",
        tmp_path / "qemu.debug.log",
        args,
        tmp_path,
    )
    drives = [command[i + 1] for i, item in enumerate(command[:-1]) if item == "-drive"]
    assert len(drives) == 3
    assert "unit=0,readonly=on" in drives[0]
    assert str(code) in drives[0]
    assert "unit=1,file=" in drives[1]
    vars_copy = Path(drives[1].split("file=", 1)[1])
    assert vars_copy.is_file() and vars_copy.read_bytes() == template.read_bytes()
    assert vars_copy != template
    assert "media=cdrom,if=ide,readonly=on" in drives[2]


def test_guest_runtime_probes_are_bounded_and_independent():
    source = flat_source(SCRIPT)
    assert '"/usr/bin/systemctl"' in source
    assert '"/usr/bin/timeout"' in source
    assert '"--connect-timeout", "2"' in source
    assert '"--max-time", "5"' in source
    assert '"/bin/sh"' in source
    assert "pgrep -x firefox-esr" in source
    assert "pgrep -x firefox" in source
    assert 'wait_for_serial_marker(serial_log, "AETHER_DESKTOP_UI_READY"' in source
    assert "timeout=min(timeout, 210)" in source


def test_wait_for_serial_marker_requires_marker(tmp_path):
    log = tmp_path / "serial.log"
    log.write_text("booting\nAETHER_DESKTOP_UI_READY\n", encoding="utf-8")
    BOOT.wait_for_serial_marker(log, "AETHER_DESKTOP_UI_READY", timeout=1)
