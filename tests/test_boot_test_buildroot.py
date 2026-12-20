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


def test_tcg_boot_does_not_autoload_nested_kvm_modules():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "module_blacklist=kvm,kvm_intel,kvm_amd" in source
    assert "modprobe.blacklist=kvm,kvm_intel,kvm_amd" in source
    assert "earlycon=uart,io,0x3f8,115200" in source
    assert '"-accel", "tcg", "-cpu", "max"' in source
    assert '"+invtsc"' not in source


def test_tcg_kernel_builder_preserves_release_rt_kvm_kernel():
    root = Path(__file__).resolve().parents[1]
    builder = (root / "scripts/build-tcg-test-kernel.sh").read_text(encoding="utf-8")
    assert 'cp "$CONFIG" "$IMAGE_DIR/linux-rt.config"' in builder
    assert "grep -qx 'CONFIG_PREEMPT_RT=y'" in builder
    assert "grep -qx 'CONFIG_KVM=m'" in builder
    assert "grep -qx 'CONFIG_KVM_INTEL=m'" in builder
    assert "grep -qx 'CONFIG_KVM_AMD=m'" in builder
    assert "restore_production_config()" in builder
    assert 'trap restore_production_config EXIT' in builder
    assert 'cp "$IMAGE_DIR/linux-rt.config" "$CONFIG"' in builder
    assert '--disable PREEMPT_RT --disable KVM --disable KVM_INTEL --disable KVM_AMD' in builder
    assert 'install -m 0644 "$TCG_IMAGE" "$IMAGE_DIR/bzImage.tcg"' in builder
    assert 'production PREEMPT_RT/KVM bzImage remains unchanged' in builder
