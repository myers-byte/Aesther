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


def test_desktop_autostart_and_qga_acceptance_verify_live_services():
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
    assert "/etc/xdg/autostart/aether-control.desktop" in build
    assert "Exec=/opt/aesther/scripts/start-desktop.sh" in build
    assert "user-session=xfce" in build
    # The ISO boot test now verifies the live desktop/API/browser through QGA;
    # a serial marker alone is not accepted as proof of a running desktop.
    assert "verify_desktop_runtime" in boot
    assert '"is-active", "--quiet", "lightdm"' in boot
    assert '"--fail", "--silent", "--show-error"' in boot
    assert '"http://127.0.0.1:8787/api/health"' in boot
    assert "pgrep -x firefox-esr" in boot
    assert "pgrep -x firefox" in boot

def test_debian_live_bootloader_uses_one_canonical_syslinux_source_and_checks_iso():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert 'BOOTLOADER_SOURCE="$WORK/config/bootloaders/isolinux"' in build
    assert 'SYSTEM_ISOLINUX_THEME="/usr/share/live/build/bootloaders/isolinux"' in build
    assert 'printf \'\' | (cd "$BOOTLOADER_SOURCE" && cpio -o -H newc)' in build
    assert 'xorriso -indev "$ISO_PATH" -find / -name "$asset" -exec lsdl 2>&1' in build
    assert 'BINARY_ISOLINUX="$WORK/config/includes.binary/isolinux"' in build
    assert 'cp -a "$BOOTLOADER_SOURCE/." "$BINARY_ISOLINUX/"' in build
    assert build.index('cp -a "$BOOTLOADER_SOURCE/." "$BINARY_ISOLINUX/"') < build.index("lb build")
    assert 'xorriso -indev "$ISO_PATH" -report_el_torito plain' in build
    assert 'grep -Fq "/isolinux/isolinux.bin"' in build
    assert "--binary-images iso-hybrid" in build
    assert "--binary-image iso-hybrid" not in build
    assert '--bootloaders "syslinux,grub-efi"' in build
    assert 'sed -i -E \'s/^[[:space:]]*timeout[[:space:]]+[0-9]+.*/timeout 50/\' "$BOOTLOADER_SOURCE/isolinux.cfg"' in build
    assert 'grep -Fqx \'timeout 50\' "$BOOTLOADER_SOURCE/isolinux.cfg"' in build
    assert build.index('timeout 50') < build.index("lb build")
    assert 'grep -Eq \'El Torito boot img[[:space:]]*:[[:space:]]*[0-9]+[[:space:]]+UEFI\'' in build
    assert 'grep -Fq "/boot/grub/efi.img"' in build
    assert 'xorriso -indev "$ISO_PATH" -find / -name "efi.img" -exec lsdl 2>&1' in build
    assert '-find / -name "$asset" -print' not in build
    assert '[[ "$ISO_ENTRY" == *"/$asset"* ]]' in build
    assert 'HYBRID_ISO="$WORK/binary.hybrid.iso"' in build
    assert 'if [[ ! -s "$HYBRID_ISO" && -s "$WORK/live-image-amd64.hybrid.iso" ]]; then' in build
    assert 'cp -f "$WORK/live-image-amd64.hybrid.iso" "$HYBRID_ISO"' in build
    assert 'cp -v "$HYBRID_ISO" "$ROOT/build/images/aetheros-desktop-amd64.iso"' in build
    # live-build can recreate binary/isolinux after configured hooks run.
    # Stage the canonical source after lb build and remaster the final ISO.
    assert "lb build" in build
    assert 'LIVE_BOOT_DIR="$WORK/binary/live"' in build
    assert 'EFI boot hand-off requires /live/vmlinuz' in build
    assert 'EFI boot hand-off requires /live/initrd.img' in build
    assert 'GRUB_CONFIG="$WORK/binary/boot/grub/grub.cfg"' in build
    assert 'set timeout_style=menu' in build
    assert 'set timeout=5' in build
    assert 'PASS: UEFI GRUB configuration has a finite five-second default boot timeout.' in build
    assert 'cp -f "$LIVE_BOOT_DIR/$LIVE_KERNEL" "$LIVE_BOOT_DIR/vmlinuz"' in build
    assert 'cp -f "$LIVE_BOOT_DIR/$LIVE_INITRD" "$LIVE_BOOT_DIR/initrd.img"' in build
    assert 'FINAL_ISOLINUX="$WORK/binary/isolinux"' in build
    assert 'cp -a "$BOOTLOADER_SOURCE/." "$FINAL_ISOLINUX/"' in build
    assert "lb binary_iso --force" in build
    assert 'isohybrid -h 255 -s 63 "$HYBRID_ISO"' in build
    assert 'xorriso -indev "$HYBRID_ISO" -report_el_torito plain' in build
    assert "El Torito boot img[[:space:]]*:[[:space:]]*[0-9]+[[:space:]]+BIOS" in build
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
    assert 'choices=("bios", "uefi")' in boot
    assert 'OVMF_CODE_4M.fd' in boot
    assert 'OVMF_VARS_4M.fd' in boot
    assert 'if=pflash,format=raw,unit=0,readonly=on' in boot
    assert 'if=pflash,format=raw,unit=1' in boot
    assert 'kvm.is_char_device()' in boot
    assert '"pc,accel={0}".format(args.accel)' in boot
    assert '"-boot", "order=d,strict=on"' in boot
    assert '"guest_errors"' in boot
    assert '"-cpu", "max"' in boot
    assert 'media=cdrom,if=ide,readonly=on' in boot
    assert 'nr=1,chardev=qga0' in boot
    assert "QEMU guest-error log" in boot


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
    assert 'ln -sfn /lib/systemd/system/qemu-guest-agent.service' in build
    assert 'Wants=systemd-udev-settle.service' in build
    assert 'StartLimitIntervalSec=0' in build
    assert 'ExecStartPre=/bin/sh -ec' in build
    assert 'for attempt in $(seq 1 60)' in build
    assert 'device=/dev/virtio-ports/org.qemu.guest_agent.0' in build
    # lb config may regenerate config/includes.chroot, so the final-image
    # QGA override and enablement link must be staged after it.
    assert build.index("lb config --ignore-system-defaults") < build.index("Stage QGA enablement after lb config")
    assert build.index("Stage QGA enablement after lb config") < build.index("lb build")



def test_desktop_iso_ci_runs_both_bios_and_uefi_boot_acceptance():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/desktop-image.yml").read_text(encoding="utf-8")
    assert "qemu-system-x86 ovmf" in workflow
    assert "debian-archive-keyring" in workflow
    assert "https://deb.debian.org/debian trixie main" in workflow
    assert "apt-cache madison live-build" in workflow
    assert "deb13u" in workflow
    assert "lb config --help" in workflow
    assert "--bootloaders" in workflow
    assert "--firmware bios" in workflow
    assert "--firmware uefi" in workflow



def test_debian_live_build_has_one_staging_pass_and_real_serial_newlines():
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/debian-live/build.sh").read_text(encoding="utf-8")
    assert build.count("\nlb build\n") == 1
    assert build.count('FINAL_ISOLINUX="$WORK/binary/isolinux"') == 1
    assert 'printf \'AETHER_DESKTOP_UI_READY\\n\' > /dev/ttyS0' in build
    assert 'printf \'\\ntimeout 50\\n\'' in build
    assert '  "$BOOTLOADER_SOURCE/isolinux.cfg" || {' not in build


def test_buildroot_image_enables_the_guest_agent_required_by_tcg_acceptance():
    root = Path(__file__).resolve().parents[1]
    build = (root / "os/build-os.sh").read_text(encoding="utf-8")
    unit = (root / "os/buildroot-external/board/aether/rootfs-overlay/etc/systemd/system/qemu-guest-agent.service").read_text(encoding="utf-8")
    assert 'QGA_UNIT="$TARGET_ROOT/etc/systemd/system/qemu-guest-agent.service"' in build
    assert 'QGA_BIN="$TARGET_ROOT/usr/bin/qemu-ga"' in build
    assert 'ln -sfn /etc/systemd/system/qemu-guest-agent.service' in build
    assert 'multi-user.target.wants/qemu-guest-agent.service' in build
    assert "ExecStart=/usr/bin/qemu-ga" in unit
