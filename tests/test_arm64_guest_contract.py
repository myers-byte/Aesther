from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_arm64_buildroot_target_is_distinct_from_x86_host_image():
    config = (ROOT / "os/buildroot-external/configs/aether_aarch64_defconfig").read_text()
    kernel = (ROOT / "os/buildroot-external/board/aether/linux-aarch64.config").read_text()
    assert "BR2_aarch64=y" in config
    assert "BR2_cortex_a55=y" in config
    assert "CONFIG_ARM64=y" in kernel
    assert "CONFIG_X86_64=y" not in kernel
    assert "BR2_PACKAGE_QEMU_GUEST_AGENT=y" in config


def test_arm64_build_and_boot_gates_are_explicit():
    build = (ROOT / "scripts/build-os-arm64.sh").read_text()
    boot = (ROOT / "scripts/boot-test-buildroot-arm64.py").read_text()
    workflow = (ROOT / ".github/workflows/aether-arm64-guest.yml").read_text()
    assert "CONFIG_PREEMPT_RT=y" in build
    assert "qemu-system-aarch64" in boot
    assert "guest-ping" in boot and "guest-info" in boot
    assert "aetheros-arm64-guest" in workflow
