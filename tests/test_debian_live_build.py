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
    assert "AETHER_DESKTOP_UI_READY" in boot

def test_debian_live_bootloader_uses_one_canonical_syslinux_source_and_checks_iso():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert 'BOOTLOADER_SOURCE="$WORK/config/bootloaders/isolinux"' in build
    assert 'SYSTEM_ISOLINUX_THEME="/usr/share/live/build/bootloaders/isolinux"' in build
    assert 'printf \'\' | (cd "$BOOTLOADER_SOURCE" && cpio -o -H newc)' in build
    # xorriso -find defaults to printing matched ISO paths; -print is not
    # a valid action. Also require the El Torito catalog to reference ISOLINUX.
    assert 'xorriso -indev "$ISO_PATH" -find / -name "$asset" 2>/dev/null' in build
    assert '-report_el_torito plain' in build
    assert 'grep -Fq "/isolinux/isolinux.bin"' in build
    assert '-find / -name "$asset" -print' not in build
    # Use live-build's binary-local-includes stage so BIOS assets are present
    # in the binary tree before the ISO is mastered. Post-build copies cannot
    # repair an ISO that has already been assembled.
    assert 'BINARY_ISOLINUX="$WORK/config/includes.binary/isolinux"' in build
    assert 'cp -a "$BOOTLOADER_SOURCE/." "$BINARY_ISOLINUX/"' in build
    assert build.index('cp -a "$BOOTLOADER_SOURCE/." "$BINARY_ISOLINUX/"') < build.index('lb build')
    assert 'FINAL_ISOLINUX="$WORK/binary/isolinux"' in build
    assert 'lb clean --binary' not in build
    assert 'lb binary_iso' not in build
    assert 'xorriso -indev "$ISO_PATH" -find / -name "$asset" -print' in build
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
    assert '"q35,accel={0}".format(args.accel)' in boot


def test_debian_live_build_includes_isohybrid_in_chroot():
    root = Path(__file__).resolve().parents[1]
    packages = (root / "os/debian-live/aetheros.list.chroot").read_text(encoding="utf-8")
    assert "syslinux-utils" in packages.splitlines()
