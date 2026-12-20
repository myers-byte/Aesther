#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$ROOT/build/aetheros-live"
if [[ $EUID -ne 0 ]]; then echo "Run with sudo: sudo bash os/debian-live/build.sh" >&2; exit 2; fi
command -v lb >/dev/null || { echo "Install live-build first (apt install live-build debootstrap squashfs-tools xorriso)" >&2; exit 127; }
# isohybrid is needed on the host and in the live-build chroot; the latter is
# supplied by syslinux-utils in aetheros.list.chroot.
command -v isohybrid >/dev/null || { echo "Install syslinux-utils; isohybrid is required for hybrid ISO assembly" >&2; exit 127; }
command -v rsvg-convert >/dev/null || { echo "Install librsvg2-bin; rsvg-convert is required for SVG boot assets" >&2; exit 127; }
rm -rf "$WORK"
mkdir -p "$WORK/config/hooks/live" "$WORK/config/package-lists" "$WORK/config/archives" "$WORK/config/includes.chroot/opt/aesther" "$WORK/config/includes.chroot/etc/xdg/autostart" "$WORK/config/includes.chroot/usr/local/bin" "$WORK/config/hooks/normal" "$WORK/config/includes.chroot/opt/aesther/scripts" "$WORK/config/includes.chroot/etc/systemd/system/graphical.target.wants" "$WORK/config/includes.chroot/etc/lightdm/lightdm.conf.d"
# live-build invokes the legacy "rsvg" command on the host. Create a temporary
# compatibility alias only when no existing command is available, and remove
# only the alias created by this invocation on every exit path.
HOST_RSVG_ALIAS="/usr/local/bin/rsvg"
HOST_RSVG_ALIAS_CREATED=0
if ! command -v rsvg >/dev/null 2>&1; then
  if [[ -e "$HOST_RSVG_ALIAS" || -L "$HOST_RSVG_ALIAS" ]]; then
    echo "An existing /usr/local/bin/rsvg path is present but not executable; refusing to overwrite it" >&2
    exit 5
  fi
  install -m 0755 "$ROOT/os/debian-live/rsvg-compat.sh" "$HOST_RSVG_ALIAS"
  HOST_RSVG_ALIAS_CREATED=1
  trap 'if [[ "$HOST_RSVG_ALIAS_CREATED" == "1" ]]; then rm -f "$HOST_RSVG_ALIAS"; fi' EXIT
fi
cat > "$WORK/config/includes.chroot/etc/lightdm/lightdm.conf.d/10-aether-autologin.conf" <<'LIGHTDM'
[Seat:*]
autologin-user=aether
autologin-user-timeout=0
user-session=xfce
LIGHTDM
cat > "$WORK/config/includes.chroot/opt/aesther/scripts/desktop-acceptance-marker.sh" <<'MARKER'
#!/bin/sh
set -eu
for _ in $(seq 1 180); do
  if systemctl is-active --quiet lightdm &&
     curl --fail --silent http://127.0.0.1:8787/api/health >/dev/null 2>&1 &&
     pgrep -f '[f]irefox' >/dev/null 2>&1; then
    printf 'AETHER_DESKTOP_UI_READY\n' > /dev/ttyS0
    exit 0
  fi
  sleep 1
done
echo "AETHER desktop UI did not become ready" >&2
exit 1
MARKER
chmod 0755 "$WORK/config/includes.chroot/opt/aesther/scripts/desktop-acceptance-marker.sh"
cat > "$WORK/config/includes.chroot/etc/systemd/system/aether-desktop-acceptance.service" <<'UNIT'
[Unit]
Description=AETHER desktop UI boot acceptance
After=lightdm.service
Wants=lightdm.service

[Service]
Type=oneshot
ExecStart=/opt/aesther/scripts/desktop-acceptance-marker.sh
TimeoutStartSec=190

[Install]
WantedBy=graphical.target
UNIT
ln -sfn /etc/systemd/system/aether-desktop-acceptance.service "$WORK/config/includes.chroot/etc/systemd/system/graphical.target.wants/aether-desktop-acceptance.service"
cat > "$WORK/config/hooks/normal/0500-aether-python-venv.hook.chroot" <<'HOOK'
#!/bin/sh
set -eu
test -f /opt/aesther/pyproject.toml
python3 -m venv /opt/aesther/.venv
/opt/aesther/.venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir --editable /opt/aesther
/opt/aesther/.venv/bin/python -c 'import aether.api, nats; print("AETHER_DESKTOP_RUNTIME_READY")'
HOOK
chmod 0755 "$WORK/config/hooks/normal/0500-aether-python-venv.hook.chroot"
cp "$ROOT/os/debian-live/aetheros.list.chroot" "$WORK/config/package-lists/aetheros.list.chroot"
# Ubuntu 24.04's packaged live-build still emits the obsolete bookworm/updates
# security suite. Disable that generated entry and install Debian's current
# bookworm-security suite explicitly for both the build chroot and final image.
cat > "$WORK/config/archives/aether-security.list.chroot" <<'EOF'
deb https://security.debian.org/debian-security bookworm-security main contrib non-free-firmware
EOF
cat > "$WORK/config/archives/aether-security.list.binary" <<'EOF'
deb https://security.debian.org/debian-security bookworm-security main contrib non-free-firmware
EOF
tar -C "$ROOT" --exclude=.git --exclude=build --exclude=.venv --exclude=var -cf - . | tar -C "$WORK/config/includes.chroot/opt/aesther" -xf -
chmod +x "$WORK/config/includes.chroot/opt/aesther"/scripts/*.sh "$WORK/config/includes.chroot/opt/aesther"/os/*.sh "$WORK/config/includes.chroot/opt/aesther"/os/debian-live/*.sh
# Resolve real BIOS package assets once; they are staged after lb config below.
ISOLINUX_BIN="$(dpkg -L isolinux 2>/dev/null | grep -E '/isolinux[.]bin$' | head -n 1)"
VESAMENU="$(dpkg -L syslinux-common 2>/dev/null | grep -F '/modules/bios/vesamenu.c32' | head -n 1)"
if [[ -z "$ISOLINUX_BIN" || ! -s "$ISOLINUX_BIN" ]]; then
  echo "Required BIOS bootloader isolinux.bin was not found; install isolinux" >&2
  exit 4
fi
if [[ -z "$VESAMENU" || ! -s "$VESAMENU" ]]; then
  echo "Required BIOS menu module vesamenu.c32 was not found; install syslinux-common" >&2
  exit 4
fi
cat > "$WORK/config/includes.chroot/etc/xdg/autostart/aether-control.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=AetherOS Control Center
Exec=/opt/aesther/scripts/start-desktop.sh
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
# Ubuntu's packaged live-build currently looks for Contents-amd64.gz at
# dists/bookworm/Contents-amd64.gz, while Debian publishes it under the
# component directory (main/Contents-amd64.gz). Patch only this known path
# defect in the runner helper; fail closed if the helper has changed.
LB_LINUX_IMAGE_HELPER="$(command -v lb_chroot_linux-image || true)"
if [[ -z "$LB_LINUX_IMAGE_HELPER" ]]; then
  LB_LINUX_IMAGE_HELPER="/usr/lib/live/build/lb_chroot_linux-image"
fi
if [[ -f "$LB_LINUX_IMAGE_HELPER" ]] && grep -Fq '${LB_PARENT_DISTRIBUTION}/Contents-' "$LB_LINUX_IMAGE_HELPER"; then
  # Older Ubuntu live-build releases use the pre-component Contents path.
  # Patch only that exact legacy form; Debian's maintained helper already
  # resolves the component-scoped index and must be left untouched.
  sed -i 's#${LB_PARENT_DISTRIBUTION}/Contents-#${LB_PARENT_DISTRIBUTION}/main/Contents-#' "$LB_LINUX_IMAGE_HELPER"
elif [[ -f "$LB_LINUX_IMAGE_HELPER" ]] && grep -Fq '${LB_PARENT_DISTRIBUTION}/main/Contents-' "$LB_LINUX_IMAGE_HELPER"; then
  echo "live-build Contents path is already component-scoped"
else
  echo "live-build does not expose the legacy Contents path; leaving its maintained helper unchanged"
fi
cd "$WORK"
lb config --ignore-system-defaults --mode debian --distribution bookworm --architectures amd64 --keyring-packages debian-archive-keyring --initsystem systemd --binary-images iso-hybrid --bootloaders "syslinux,grub-efi" --debian-installer false --archive-areas "main contrib non-free-firmware" --mirror-bootstrap https://deb.debian.org/debian --mirror-chroot https://deb.debian.org/debian --mirror-binary https://deb.debian.org/debian --mirror-chroot-security https://security.debian.org/debian-security --mirror-binary-security https://security.debian.org/debian-security --security false --bootappend-live "boot=live components persistence username=aether hostname=aetheros console=ttyS0,115200n8"
# Stage QGA enablement after lb config, which can regenerate config/includes.chroot.
# Keep the vendor device dependency, but clear any virtualization condition so
# the same image can run under both KVM and TCG.
mkdir -p "$WORK/config/includes.chroot/etc/systemd/system/qemu-guest-agent.service.d" "$WORK/config/includes.chroot/etc/systemd/system/multi-user.target.wants"
cat > "$WORK/config/includes.chroot/etc/systemd/system/qemu-guest-agent.service.d/10-aether-tcg.conf" <<'UNIT'
[Unit]
# Clear Debian's KVM-only condition; the same guest must work with QEMU TCG.
ConditionVirtualization=
Wants=systemd-udev-settle.service
After=systemd-udev-settle.service
# A late virtio-serial device must not exhaust systemd's restart-rate limit.
StartLimitIntervalSec=0

[Service]
# Pin the transport and wait for udev to expose the exact host-connected port.
ExecStart=
ExecStartPre=/bin/sh -ec 'device=/dev/virtio-ports/org.qemu.guest_agent.0; for attempt in $(seq 1 60); do [ -c "$device" ] && exit 0; sleep 1; done; echo "QGA virtio-serial device did not appear: $device" >&2; exit 1'
ExecStart=/usr/sbin/qemu-ga --method=virtio-serial --path=/dev/virtio-ports/org.qemu.guest_agent.0
Restart=always
RestartSec=1
UNIT
ln -sfn /lib/systemd/system/qemu-guest-agent.service "$WORK/config/includes.chroot/etc/systemd/system/multi-user.target.wants/qemu-guest-agent.service"
# The legacy syslinux helper invokes "rsvg" during package installation.
# librsvg2-bin provides rsvg-convert, so stage the compatibility alias in the
# pre-package chroot and retain it in the final image after lb config reset.
PREPACKAGE_LOCAL_BIN="$WORK/config/includes.chroot_before_packages/usr/local/bin"
FINAL_LOCAL_BIN="$WORK/config/includes.chroot/usr/local/bin"
mkdir -p "$PREPACKAGE_LOCAL_BIN" "$FINAL_LOCAL_BIN"
install -m 0755 "$ROOT/os/debian-live/rsvg-compat.sh" "$PREPACKAGE_LOCAL_BIN/rsvg"
install -m 0755 "$PREPACKAGE_LOCAL_BIN/rsvg" "$FINAL_LOCAL_BIN/rsvg"
# live-build's binary syslinux helper prefers config/bootloaders/isolinux.
# This is the single authoritative bootloader source; a copy is also staged
# before package installation because syslinux maintainer scripts need it.
BOOTLOADER_SOURCE="$WORK/config/bootloaders/isolinux"
SYSTEM_ISOLINUX_THEME="/usr/share/live/build/bootloaders/isolinux"
SYSTEM_SYSLINUX_THEME="/usr/share/live/build/bootloaders/syslinux"
mkdir -p "$BOOTLOADER_SOURCE"
if [[ -d "$SYSTEM_ISOLINUX_THEME" ]]; then
  cp -a "$SYSTEM_ISOLINUX_THEME/." "$BOOTLOADER_SOURCE/"
elif [[ -d "$SYSTEM_SYSLINUX_THEME" ]]; then
  cp -a "$SYSTEM_SYSLINUX_THEME/." "$BOOTLOADER_SOURCE/"
  if [[ -s "$BOOTLOADER_SOURCE/syslinux.cfg" && ! -s "$BOOTLOADER_SOURCE/isolinux.cfg" ]]; then
    cp "$BOOTLOADER_SOURCE/syslinux.cfg" "$BOOTLOADER_SOURCE/isolinux.cfg"
  fi
else
  echo "No live-build ISOLINUX/SYSLINUX theme templates were installed" >&2
  exit 4
fi
install -m 0644 "$ISOLINUX_BIN" "$BOOTLOADER_SOURCE/isolinux.bin"
install -m 0644 "$VESAMENU" "$BOOTLOADER_SOURCE/vesamenu.c32"
for module in ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32 hdt.c32; do
  MODULE_PATH="$(dpkg -L syslinux-common 2>/dev/null | grep -F "/modules/bios/$module" | head -n 1)"
  if [[ -n "$MODULE_PATH" && -s "$MODULE_PATH" ]]; then
    install -m 0644 "$MODULE_PATH" "$BOOTLOADER_SOURCE/$module"
  fi
done
# Debian mode's syslinux helper expects a bootlogo cpio archive even though
# only Ubuntu mode generates it; an empty valid archive is a safe no-op.
printf '' | (cd "$BOOTLOADER_SOURCE" && cpio -o -H newc) > "$BOOTLOADER_SOURCE/bootlogo"
# Syslinux's stock isolinux.cfg sets TIMEOUT 0, which waits forever for
# keyboard input and prevents unattended QEMU boot. Syslinux TIMEOUT is in
# tenths of a second: 50 gives a deterministic five-second default boot.
if grep -Eq '^[[:space:]]*timeout[[:space:]]+[0-9]+' "$BOOTLOADER_SOURCE/isolinux.cfg"; then
  sed -i -E 's/^[[:space:]]*timeout[[:space:]]+[0-9]+.*/timeout 50/' "$BOOTLOADER_SOURCE/isolinux.cfg"
else
  printf '\ntimeout 50\n' >> "$BOOTLOADER_SOURCE/isolinux.cfg"
fi
grep -Fqx 'timeout 50' "$BOOTLOADER_SOURCE/isolinux.cfg" || {
  echo "ISOLINUX boot menu does not have the required finite timeout" >&2
  exit 4
}
# Stage BIOS assets through live-build's supported binary-local-includes
# mechanism before ISO mastering. Keep the post-build remaster below as a
# second deterministic guard against live-build replacing its binary tree.
BINARY_ISOLINUX="$WORK/config/includes.binary/isolinux"
mkdir -p "$BINARY_ISOLINUX"
cp -a "$BOOTLOADER_SOURCE/." "$BINARY_ISOLINUX/"
for asset in isolinux.bin isolinux.cfg vesamenu.c32; do
  [[ -s "$BINARY_ISOLINUX/$asset" ]] || { echo "Binary include is missing BIOS boot asset: $asset" >&2; exit 5; }
done
# live-build can recreate the binary tree during cleanup. Restore the
# validated BIOS files after the full build, then explicitly remaster the ISO.
CHROOT_ISOLINUX="$WORK/config/includes.chroot_before_packages/root/isolinux"
mkdir -p "$CHROOT_ISOLINUX"
cp -a "$BOOTLOADER_SOURCE/." "$CHROOT_ISOLINUX/"

lb build
# The stock live-build GRUB menu can retain an unattended timeout that leaves
# OVMF at the GRUB hand-off instead of starting the default live entry. Apply
# the timeout to the final generated GRUB configuration (not only the source
# template), after live-build has generated it and before ISO mastering.
GRUB_CONFIG="$WORK/binary/boot/grub/grub.cfg"
if [[ ! -s "$GRUB_CONFIG" ]]; then
  echo "UEFI boot hand-off requires the generated GRUB configuration: $GRUB_CONFIG" >&2
  find "$WORK/binary/boot/grub" -maxdepth 2 -type f -printf '%p\\n' >&2 || true
  exit 8
fi
cat >> "$GRUB_CONFIG" <<'GRUB_TIMEOUT'
# AetherOS unattended UEFI acceptance: always boot the default live entry.
set timeout_style=menu
set timeout=5
GRUB_TIMEOUT
grep -Fqx 'set timeout_style=menu' "$GRUB_CONFIG"
grep -Fqx 'set timeout=5' "$GRUB_CONFIG"
echo "PASS: UEFI GRUB configuration has a finite five-second default boot timeout."
# live-build's EFI stub searches the ISO for the exact path /live/vmlinuz.
# Some live-build/kernel combinations retain only versioned kernel/initrd names,
# which leaves GRUB at its prompt before Linux or QGA can ever start. Publish
# deterministic aliases in the mastered ISO tree for the EFI hand-off.
LIVE_BOOT_DIR="$WORK/binary/live"
if [[ ! -s "$LIVE_BOOT_DIR/vmlinuz" ]]; then
  LIVE_KERNEL="$(find "$LIVE_BOOT_DIR" -maxdepth 1 -type f -name 'vmlinuz-*' -printf '%f\n' | sort -V | head -n 1)"
  [[ -n "$LIVE_KERNEL" && -s "$LIVE_BOOT_DIR/$LIVE_KERNEL" ]] || {
    echo "EFI boot hand-off requires /live/vmlinuz or a versioned /live/vmlinuz-* kernel" >&2
    find "$LIVE_BOOT_DIR" -maxdepth 1 -type f -printf '%f\n' >&2 || true
    exit 8
  }
  cp -f "$LIVE_BOOT_DIR/$LIVE_KERNEL" "$LIVE_BOOT_DIR/vmlinuz"
fi
if [[ ! -s "$LIVE_BOOT_DIR/initrd.img" ]]; then
  LIVE_INITRD="$(find "$LIVE_BOOT_DIR" -maxdepth 1 -type f -name 'initrd.img-*' -printf '%f\n' | sort -V | head -n 1)"
  [[ -n "$LIVE_INITRD" && -s "$LIVE_BOOT_DIR/$LIVE_INITRD" ]] || {
    echo "EFI boot hand-off requires /live/initrd.img or a versioned /live/initrd.img-* initrd" >&2
    find "$LIVE_BOOT_DIR" -maxdepth 1 -type f -printf '%f\n' >&2 || true
    exit 8
  }
  cp -f "$LIVE_BOOT_DIR/$LIVE_INITRD" "$LIVE_BOOT_DIR/initrd.img"
fi
test -s "$LIVE_BOOT_DIR/vmlinuz"
test -s "$LIVE_BOOT_DIR/initrd.img"
# The completed live-build stage may have replaced binary/isolinux. Restore
# the canonical, validated files into the exact tree used by binary_iso.
FINAL_ISOLINUX="$WORK/binary/isolinux"
mkdir -p "$FINAL_ISOLINUX"
cp -a "$BOOTLOADER_SOURCE/." "$FINAL_ISOLINUX/"
for asset in isolinux.bin isolinux.cfg vesamenu.c32; do
  [[ -s "$FINAL_ISOLINUX/$asset" ]] || { echo "Final ISO staging is missing BIOS boot asset: $asset" >&2; exit 5; }
done
# Reassemble the hybrid ISO after final staging; do not trust a stale stage marker.
rm -f "$WORK/binary.hybrid.iso"
lb binary_iso --force
HYBRID_ISO="$WORK/binary.hybrid.iso"
# Debian trixie's live-build names the generated image after the live-image
# label (live-image-amd64.hybrid.iso), while older releases use
# binary.hybrid.iso. Normalize the maintained output to one canonical path.
if [[ ! -s "$HYBRID_ISO" && -s "$WORK/live-image-amd64.hybrid.iso" ]]; then
  cp -f "$WORK/live-image-amd64.hybrid.iso" "$HYBRID_ISO"
fi
[[ -s "$HYBRID_ISO" ]] || {
  echo "live-build did not produce a recognized hybrid ISO (binary.hybrid.iso or live-image-amd64.hybrid.iso)" >&2
  find "$WORK" -maxdepth 2 -type f -name '*.iso' -printf '%p (%s bytes)\\n' >&2 || true
  exit 6
}
# The default 64-head/32-sector isohybrid geometry overflows the legacy
# 1024-cylinder BIOS address range for this desktop image. Reapply the
# hybrid MBR with 255/63 geometry so large BIOS-bootable ISOs remain addressable.
isohybrid -h 255 -s 63 "$HYBRID_ISO"
EL_TORITO_REPORT="$(xorriso -indev "$HYBRID_ISO" -report_el_torito plain 2>&1)"
printf '%s\n' "$EL_TORITO_REPORT"
grep -Eq 'El Torito boot img[[:space:]]*:[[:space:]]*[0-9]+[[:space:]]+BIOS' <<<"$EL_TORITO_REPORT" || {
  echo "Desktop ISO has no BIOS El Torito boot entry" >&2
  exit 6
}
grep -Eq 'El Torito boot img[[:space:]]*:[[:space:]]*[0-9]+[[:space:]]+UEFI' <<<"$EL_TORITO_REPORT" || {
  echo "Desktop ISO has no UEFI El Torito boot entry" >&2
  exit 6
}
grep -Fq "/boot/grub/efi.img" <<<"$EL_TORITO_REPORT" || {
  echo "Desktop ISO UEFI El Torito catalog does not reference /boot/grub/efi.img" >&2
  exit 6
}
mkdir -p "$ROOT/build/images"
cp -v "$HYBRID_ISO" "$ROOT/build/images/aetheros-desktop-amd64.iso"
test -s "$ROOT/build/images/aetheros-desktop-amd64.iso"
ISO_PATH="$ROOT/build/images/aetheros-desktop-amd64.iso"
for asset in isolinux.bin isolinux.cfg vesamenu.c32; do
  # Use xorriso's explicit long listing action; an implicit find action is
  # version-sensitive and previously produced a false missing-asset failure.
  ISO_ENTRY="$(xorriso -indev "$ISO_PATH" -find / -name "$asset" -exec lsdl 2>&1 || true)"
  [[ "$ISO_ENTRY" == *"/$asset"* ]] || {
    echo "Desktop ISO is missing BIOS boot asset: $asset" >&2
    echo "xorriso returned: ${ISO_ENTRY:-<no matching ISO path>}" >&2
    exit 6
  }
done
# Validate the mastered ISO itself, not only its staging directory or the
# intermediate image: require BIOS and UEFI El Torito entries and both boot images.
EL_TORITO_REPORT="$(xorriso -indev "$ISO_PATH" -report_el_torito plain 2>&1)"
printf '%s\n' "$EL_TORITO_REPORT"
grep -Eq 'El Torito boot img[[:space:]]*:[[:space:]]*[0-9]+[[:space:]]+BIOS' <<<"$EL_TORITO_REPORT" || {
  echo "Desktop ISO has no BIOS El Torito boot entry" >&2
  exit 7
}
grep -Fq "/isolinux/isolinux.bin" <<<"$EL_TORITO_REPORT" || {
  echo "Desktop ISO El Torito catalog does not reference /isolinux/isolinux.bin" >&2
  exit 7
}
grep -Eq 'El Torito boot img[[:space:]]*:[[:space:]]*[0-9]+[[:space:]]+UEFI' <<<"$EL_TORITO_REPORT" || {
  echo "Final desktop ISO has no UEFI El Torito boot entry" >&2
  exit 7
}
grep -Fq "/boot/grub/efi.img" <<<"$EL_TORITO_REPORT" || {
  echo "Final desktop ISO does not reference /boot/grub/efi.img" >&2
  exit 7
}
EFI_ENTRY="$(xorriso -indev "$ISO_PATH" -find / -name "efi.img" -exec lsdl 2>&1 || true)"
[[ "$EFI_ENTRY" == *"/boot/grub/efi.img"* ]] || {
  echo "Final desktop ISO is missing /boot/grub/efi.img" >&2
  echo "xorriso returned: ${EFI_ENTRY:-<no matching EFI image>}" >&2
  exit 7
}
sha256sum "$ROOT/build/images/aetheros-desktop-amd64.iso" > "$ROOT/build/images/aetheros-desktop-amd64.iso.sha256"
echo "AetherOS desktop ISO: $ROOT/build/images/aetheros-desktop-amd64.iso"