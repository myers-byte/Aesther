from pathlib import Path


def test_debian_live_image_includes_rsvg_compatibility_for_boot_asset_conversion():
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    packages = (root / "os/debian-live/aetheros.list.chroot").read_text(encoding="utf-8")
    assert "command -v rsvg-convert" in build
    assert 'install -m 0755 "$ROOT/os/debian-live/rsvg-compat.sh" "$HOST_RSVG_ALIAS"' in build
    assert "librsvg2-bin" in packages


def test_debian_live_build_preinstalls_python_runtime_offline_at_first_boot():
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert "0500-aether-python-venv.hook.chroot" in build
    assert "pip install --disable-pip-version-check --no-cache-dir --editable /opt/aesther" in build
    assert "import aether.api, nats" in build


def test_desktop_autostart_waits_for_api_and_browser_and_emits_acceptance_marker():
    root = Path(__file__).resolve().parents[1]
    start = (root / "scripts/start-desktop.sh").read_text(encoding="utf-8")
    boot = (root / "scripts/boot-test-iso.py").read_text(encoding="utf-8")
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert 'curl --fail --silent "$API_URL/api/health"' in start
    assert 'command -v firefox-esr' in start
    assert 'tail -n 80 "$STATE_DIR/control-center.log"' in start
    assert 'tail -n 80 "$STATE_DIR/browser.log"' in start
    assert "AETHER_DESKTOP_UI_READY" in build
    assert "desktop-acceptance-marker.sh" in build
    assert "autologin-user=aether" in build
    assert "user-session=xfce" in build
    assert "systemctl is-active --quiet lightdm" in build
    assert "curl --fail --silent http://127.0.0.1:8787/api/health" in build
    assert "pgrep -x firefox-esr" in build
    assert "AETHER_DESKTOP_UI_READY" in build
    assert "AETHER_DESKTOP_UI_READY" in boot
    assert "verify_desktop_runtime" in boot
    assert '["is-active", "--quiet", "lightdm"]' in boot
    assert '"http://127.0.0.1:8787/api/health"' in boot
    assert '"-af", "[f]irefox"' in boot
    assert 'description="Boot-test the AetherOS desktop ISO with QEMU TCG or KVM"' in boot
    assert "wait_for_serial_marker" in boot
    assert "printf 'AETHER_DESKTOP_UI_READY\\n'" in build

def test_debian_live_bootloader_uses_one_canonical_syslinux_source_and_checks_iso():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert 'BOOTLOADER_SOURCE="$WORK/config/bootloaders/isolinux"' in build
    assert 'SYSTEM_ISOLINUX_THEME="/usr/share/live/build/bootloaders/isolinux"' in build
    assert "timeout 50" in build
    assert "DEFAULT aetheros" in build
    assert "KERNEL /live/vmlinuz" in build
    assert "INITRD /live/initrd.img" in build
    assert "SERIAL 0 115200" in build
    assert "-report_el_torito plain" in build
    assert "finite five-second boot timeout" in build
    assert "timeout[[:space:]]+0" in build

    assert 'printf \'\' | (cd "$BOOTLOADER_SOURCE" && cpio -o -H newc)' in build
    assert 'xorriso -indev "$ISO_PATH" -find / -name "$asset" -exec lsdl' in build
    # live-build can recreate binary/isolinux after configured hooks run.
    # Stage the canonical source after lb build and remaster the final ISO.
    assert "lb build" in build
    assert 'FINAL_ISOLINUX="$WORK/binary/isolinux"' in build
    assert 'cp -a "$BOOTLOADER_SOURCE/." "$FINAL_ISOLINUX/"' in build
    assert "lb binary_iso --force" in build
    assert build.index("lb build") < build.index("FINAL_ISOLINUX=") < build.index("lb binary_iso --force")
    assert 'HOST_ISOLINUX="/root/isolinux"' not in build

def test_legacy_rsvg_alias_exists_before_package_install_and_in_final_image():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert 'PREPACKAGE_LOCAL_BIN="$WORK/config/includes.chroot_before_packages/usr/local/bin"' in build
    assert 'install -m 0755 "$ROOT/os/debian-live/rsvg-compat.sh" "$PREPACKAGE_LOCAL_BIN/rsvg"' in build
    assert 'install -m 0755 "$PREPACKAGE_LOCAL_BIN/rsvg" "$FINAL_LOCAL_BIN/rsvg"' in build
    adapter = (root / "os/debian-live/rsvg-compat.sh").read_text(encoding="utf-8")
    assert '--output "$output" "$input"' in adapter
    assert '[ "$#" -eq 2 ]' in adapter


def test_debian_live_image_includes_qemu_guest_agent_for_host_channel():
    root = Path(__file__).resolve().parents[1]
    packages = (root / "os/debian-live/aetheros.list.chroot").read_text(encoding="utf-8")
    assert "qemu-guest-agent" in packages.splitlines()


def test_desktop_iso_acceptance_supports_tcg_and_real_kvm():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    boot = (root / "scripts/boot-test-iso.py").read_text(encoding="utf-8")
    assert 'choices=("tcg", "kvm")' in boot
    assert 'kvm.is_char_device()' in boot
    assert '"pc,accel={0}".format(args.accel)' in boot
    assert 'media=cdrom,if=ide,readonly=on' in boot
    assert 'isa-debugcon,iobase=0x402,chardev=biosdebug' in boot
    assert '"qemu64"' in boot


def test_debian_live_build_includes_isohybrid_in_chroot():
    root = Path(__file__).resolve().parents[1]
    packages = (root / "os/debian-live/aetheros.list.chroot").read_text(encoding="utf-8")
    assert "syslinux-utils" in packages.splitlines()

def test_debian_live_enables_qemu_guest_agent_under_tcg():
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert "ConditionVirtualization=" in build
    assert "qemu-guest-agent.service.d/10-aether-tcg.conf" in build
    assert 'multi-user.target.wants/qemu-guest-agent.service' in build
    assert "ConditionVirtualization=" in build
    assert "ExecStart=/usr/sbin/qemu-ga --method=virtio-serial --path=/dev/virtio-ports/org.qemu.guest_agent.0" in build
    assert "Restart=always" in build
    assert 'ln -sfn /lib/systemd/system/qemu-guest-agent.service' in build
    # lb config may regenerate config/includes.chroot, so the final-image
    # QGA override and enablement link must be staged after it.
    assert build.index("lb config --ignore-system-defaults") < build.index("Stage QGA enablement after lb config")
    assert build.index("Stage QGA enablement after lb config") < build.index("lb build")
    assert "aether-control.service" in build
    assert "StateDirectory=aether" in build
    assert "ExecStart=/opt/aesther/.venv/bin/python -m aether.api" in build
    assert "AETHER_API_HOST=127.0.0.1" in build
    assert "multi-user.target.wants/aether-control.service" in build
    assert build.index("Stage QGA enablement after lb config") < build.index("aether-control.service") < build.index("lb build")
