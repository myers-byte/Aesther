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
mkdir -p "$WORK/config/hooks/live" "$WORK/config/package-lists" "$WORK/config/archives" "$WORK/config/includes.binary/isolinux" "$WORK/config/includes.chroot/opt/aesther" "$WORK/config/includes.chroot/etc/skel/.config/autostart" "$WORK/config/includes.chroot/usr/local/bin" "$WORK/config/hooks/normal" "$WORK/config/includes.chroot/opt/aesther/scripts" "$WORK/config/includes.chroot/etc/systemd/system/graphical.target.wants" "$WORK/config/includes.chroot/etc/lightdm/lightdm.conf.d"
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
     (pgrep -x firefox-esr >/dev/null 2>&1 || pgrep -x firefox >/dev/null 2>&1); then
    printf 'AETHER_DESKTOP_UI_READY\\n' > /dev/ttyS0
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
cat > "$WORK/config/includes.chroot/etc/skel/.config/autostart/aether-control.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=AetherOS Control Center
Exec=xfce4-terminal --command=/opt/aesther/scripts/start-desktop.sh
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
  sed -i 's#${LB_PARENT_DISTRIBUTION}/Contents-#${LB_PARENT_DISTRIBUTION}/main/Contents-#' "$LB_LINUX_IMAGE_HELPER"
elif [[ ! -f "$LB_LINUX_IMAGE_HELPER" ]] || ! grep -Fq '${LB_PARENT_DISTRIBUTION}/main/Contents-' "$LB_LINUX_IMAGE_HELPER"; then
  echo "Unsupported live-build helper: cannot safely apply Debian Contents path fix" >&2
  exit 3
fi
cd "$WORK"
lb config --ignore-system-defaults --mode debian --distribution bookworm --architectures amd64 --keyring-packages debian-archive-keyring --initsystem systemd --binary-images iso-hybrid --bootloader syslinux --debian-installer false --archive-areas "main contrib non-free-firmware" --mirror-bootstrap https://deb.debian.org/debian --mirror-chroot https://deb.debian.org/debian --mirror-binary https://deb.debian.org/debian --mirror-chroot-security https://security.debian.org/debian-security --mirror-binary-security https://security.debian.org/debian-security --security false --bootappend-live "boot=live components persistence username=aether hostname=aetheros console=ttyS0,115200n8"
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
for asset in isolinux.bin isolinux.cfg vesamenu.c32 live.cfg.in stdmenu.cfg menu.cfg bootlogo; do
  [[ -s "$BOOTLOADER_SOURCE/$asset" ]] || { echo "Missing required BIOS boot asset: $asset" >&2; exit 4; }
done
# Binary local includes are merged into the medium by live-build after its
# bootloader preparation and before ISO assembly. This is the supported stage
# for authoritative custom boot files; post-build copies cannot change an ISO
# that has already been mastered.
BINARY_ISOLINUX="$WORK/config/includes.binary/isolinux"
mkdir -p "$BINARY_ISOLINUX"
cp -a "$BOOTLOADER_SOURCE/." "$BINARY_ISOLINUX/"
for asset in isolinux.bin isolinux.cfg vesamenu.c32; do
  [[ -s "$BINARY_ISOLINUX/$asset" ]] || { echo "Binary include is missing BIOS boot asset: $asset" >&2; exit 5; }
done

lb build
FINAL_ISOLINUX="$WORK/binary/isolinux"
for asset in isolinux.bin isolinux.cfg vesamenu.c32; do
  [[ -s "$FINAL_ISOLINUX/$asset" ]] || { echo "Final binary tree is missing BIOS boot asset: $asset" >&2; exit 5; }
done
mkdir -p "$ROOT/build/images"
find "$WORK" -maxdepth 1 -type f -name '*.iso' -exec cp -v {} "$ROOT/build/images/aetheros-desktop-amd64.iso" \;
test -s "$ROOT/build/images/aetheros-desktop-amd64.iso"
ISO_PATH="$ROOT/build/images/aetheros-desktop-amd64.iso"
# Validate the mastered ISO itself; a populated live-build staging tree is not sufficient.
for asset in isolinux.bin isolinux.cfg vesamenu.c32; do
  # xorriso -find uses its default "echo" action; "-print" is not a
  # supported find action and can make a valid ISO look as if assets are absent.
  ISO_ENTRY="$(xorriso -indev "$ISO_PATH" -find / -name "$asset" 2>/dev/null || true)"
  [[ "$ISO_ENTRY" == *"/$asset"* ]] || {
    echo "Desktop ISO is missing BIOS boot asset: $asset" >&2
    echo "xorriso returned: ${ISO_ENTRY:-<no matching ISO path>}" >&2
    exit 6
  }
done
# File presence alone is insufficient: require a readable El Torito BIOS
# boot catalog that points at the expected ISOLINUX image.
ELTORITO_REPORT="$(xorriso -indev "$ISO_PATH" -report_el_torito plain 2>&1)"
printf '%s\\n' "$ELTORITO_REPORT" | grep -Fq "/isolinux/isolinux.bin" || {
  echo "Desktop ISO El Torito catalog does not reference /isolinux/isolinux.bin" >&2
  printf '%s\\n' "$ELTORITO_REPORT" >&2
  exit 7
}
sha256sum "$ROOT/build/images/aetheros-desktop-amd64.iso" > "$ROOT/build/images/aetheros-desktop-amd64.iso.sha256"
echo "AetherOS desktop ISO: $ROOT/build/images/aetheros-desktop-amd64.iso"
