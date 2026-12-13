from pathlib import Path


def test_buildroot_aetheros_builds_and_enables_guest_agent_service():
    root = Path(__file__).resolve().parents[1]
    config = (root / "os/buildroot-external/configs/aether_x86_64_defconfig").read_text(encoding="utf-8")
    package = (root / "os/buildroot-external/package/aether-control/aether-control.mk").read_text(encoding="utf-8")
    service_path = root / "os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/qemu-guest-agent.service"
    service = service_path.read_text(encoding="utf-8")
    assert "BR2_PACKAGE_QEMU_GUEST_AGENT=y" in config.splitlines()
    assert "$(TARGET_DIR)/etc/systemd/system/qemu-guest-agent.service" in package
    assert "../qemu-guest-agent.service" in package
    assert "qemu-ga -m virtio-serial -p /dev/virtio-ports/org.qemu.guest_agent.0" in service
    assert "ConditionPathExists=/dev/virtio-ports/org.qemu.guest_agent.0" in service
    assert "BindsTo=dev-virtio\\x2dports-org.qemu.guest_agent.0.device" in service


def test_debian_live_image_installs_guest_agent_package():
    root = Path(__file__).resolve().parents[1]
    packages = (root / "os/debian-live/aetheros.list.chroot").read_text(encoding="utf-8")
    assert "qemu-guest-agent" in packages.splitlines()
