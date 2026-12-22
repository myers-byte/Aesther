from pathlib import Path


def test_buildroot_aetheros_builds_and_enables_guest_agent_service():
    root = Path(__file__).resolve().parents[1]
    config = (root / "os/buildroot-external/configs/aether_x86_64_defconfig").read_text(encoding="utf-8")
    package = (root / "os/buildroot-external/package/aether-control/aether-control.mk").read_text(encoding="utf-8")
    service_path = (
        root / "os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/qemu-guest-agent.service"
    )
    service = service_path.read_text(encoding="utf-8")
    assert "BR2_PACKAGE_QEMU_GUEST_AGENT=y" in config.splitlines()
    assert "$(TARGET_DIR)/etc/systemd/system/qemu-guest-agent.service" in package
    assert "../qemu-guest-agent.service" in package
    assert "qemu-ga -m virtio-serial -p /dev/virtio-ports/org.qemu.guest_agent.0" in service
    assert "ConditionPathExists=/dev/virtio-ports/org.qemu.guest_agent.0" in service
    assert "BindsTo=dev-virtio\\x2dports-org.qemu.guest_agent.0.device" in service
    boot_test = (root / "scripts/boot-test-buildroot.py").read_text(encoding="utf-8")
    assert '"/usr/bin/qemu-ga"' in boot_test
    assert '"/etc/systemd/system/multi-user.target.wants/qemu-guest-agent.service"' in boot_test


def test_both_image_boot_acceptance_scripts_require_live_guest_agent_handshake():
    root = Path(__file__).resolve().parents[1]
    scripts = [
        root / "scripts/boot-test-buildroot.py",
        root / "scripts/boot-test-iso.py",
    ]
    for path in scripts:
        source = path.read_text(encoding="utf-8")
        assert '"guest-ping"' in source
        assert '"guest-info"' in source
        assert "virtserialport," in source
        assert "chardev=qga0" in source
        assert "name=org.qemu.guest_agent.0" in source
        assert "QEMU Guest Agent handshake failed" in source
