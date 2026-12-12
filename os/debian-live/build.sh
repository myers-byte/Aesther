#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$ROOT/build/aetheros-live"
if [[ $EUID -ne 0 ]]; then echo "Run with sudo: sudo bash os/debian-live/build.sh" >&2; exit 2; fi
command -v lb >/dev/null || { echo "Install live-build first (apt install live-build debootstrap squashfs-tools xorriso)" >&2; exit 127; }
command -v rsvg-convert >/dev/null || { echo "Install librsvg2-bin; rsvg-convert is required for SVG boot assets" >&2; exit 127; }
rm -rf "$WORK"
mkdir -p "$WORK/config/package-lists" "$WORK/config/archives" "$WORK/config/includes.chroot/opt/aesther" "$WORK/config/includes.chroot/etc/skel/.config/autostart" "$WORK/config/includes.chroot/usr/local/bin" "$WORK/config/hooks/normal" "$WORK/config/includes.chroot/opt/aesther/scripts" "$WORK/config/includes.chroot/etc/systemd/system/graphical.target.wants" "$WORK/config/includes.chroot/etc/lightdm/lightdm.conf.d"
# Keep the compatibility alias inside the disposable build tree; never overwrite
# a host-provided /usr/local/bin/rsvg executable.
COMPAT_BIN="$WORK/compat-bin"
mkdir -p "$COMPAT_BIN"
if ! command -v rsvg >/dev/null 2>&1; then
  ln -s "$(command -v rsvg-convert)" "$COMPAT_BIN/rsvg"
  export PATH="$COMPAT_BIN:$PATH"
fi
ln -sfn /usr/bin/rsvg-convert "$WORK/config/includes.chroot/usr/local/bin/rsvg"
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
# The syslinux package maintainer scripts need these files before package
# installation completes. includes.chroot is applied too late (after package
# installation), so stage the real BIOS files in includes.chroot_before_packages.
# Keep a copy in includes.chroot as well for the final live filesystem.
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
CHROOT_ISOLINUX="$WORK/config/includes.chroot_before_packages/root/isolinux"
FINAL_ISOLINUX="$WORK/config/includes.chroot/root/isolinux"
mkdir -p "$CHROOT_ISOLINUX" "$FINAL_ISOLINUX"
install -m 0644 "$ISOLINUX_BIN" "$CHROOT_ISOLINUX/isolinux.bin"
install -m 0644 "$VESAMENU" "$CHROOT_ISOLINUX/vesamenu.c32"
for module in ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32 hdt.c32; do
  MODULE_PATH="$(dpkg -L syslinux-common 2>/dev/null | grep -F "/modules/bios/$module" | head -n 1)"
  if [[ -n "$MODULE_PATH" && -s "$MODULE_PATH" ]]; then
    install -m 0644 "$MODULE_PATH" "$CHROOT_ISOLINUX/$module"
  fi
done
# Also retain the assets in the completed image for diagnostics/recovery.
cp -a "$CHROOT_ISOLINUX/." "$FINAL_ISOLINUX/"
test -s "$CHROOT_ISOLINUX/isolinux.bin"
test -s "$CHROOT_ISOLINUX/vesamenu.c32"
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
lb config --ignore-system-defaults --mode debian --distribution bookworm --architectures amd64 --keyring-packages debian-archive-keyring --initsystem systemd --binary-images iso-hybrid --debian-installer false --archive-areas "main contrib non-free-firmware" --mirror-bootstrap https://deb.debian.org/debian --mirror-chroot https://deb.debian.org/debian --mirror-binary https://deb.debian.org/debian --mirror-chroot-security https://security.debian.org/debian-security --mirror-binary-security https://security.debian.org/debian-security --security false --bootappend-live "boot=live components persistence username=aether hostname=aetheros console=ttyS0,115200n8"
# lb config resets generated configuration directories. Re-stage the BIOS
# assets afterwards so live-build's pre-package chroot hook can expose real
# files (not broken syslinux symlinks) to the syslinux maintainer scripts.
CHROOT_ISOLINUX="$WORK/config/includes.chroot_before_packages/root/isolinux"
FINAL_ISOLINUX="$WORK/config/includes.chroot/root/isolinux"
mkdir -p "$CHROOT_ISOLINUX" "$FINAL_ISOLINUX"
install -m 0644 "$ISOLINUX_BIN" "$CHROOT_ISOLINUX/isolinux.bin"
install -m 0644 "$VESAMENU" "$CHROOT_ISOLINUX/vesamenu.c32"
for module in ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32 hdt.c32; do
  MODULE_PATH="$(dpkg -L syslinux-common 2>/dev/null | grep -F "/modules/bios/$module" | head -n 1)"
  if [[ -n "$MODULE_PATH" && -s "$MODULE_PATH" ]]; then
    install -m 0644 "$MODULE_PATH" "$CHROOT_ISOLINUX/$module"
  fi
done
cp -a "$CHROOT_ISOLINUX/." "$FINAL_ISOLINUX/"
test -s "$CHROOT_ISOLINUX/isolinux.bin"
test -s "$CHROOT_ISOLINUX/vesamenu.c32"

# lb config may reset the live-build workspace and host bootloader staging.
# Stage the host-side files only after configuration, immediately before build.
# The Debian live-build binary syslinux stage also reads this host path.
# Copy real files (not symlinks) here as well as into includes.chroot below.
HOST_ISOLINUX="/root/isolinux"
mkdir -p "$HOST_ISOLINUX"
install -m 0644 "$ISOLINUX_BIN" "$HOST_ISOLINUX/isolinux.bin"
install -m 0644 "$VESAMENU" "$HOST_ISOLINUX/vesamenu.c32"
for module in ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32 hdt.c32; do
  MODULE_PATH="$(dpkg -L syslinux-common 2>/dev/null | grep -F "/modules/bios/$module" | head -n 1)"
  if [[ -n "$MODULE_PATH" && -s "$MODULE_PATH" ]]; then
    install -m 0644 "$MODULE_PATH" "$HOST_ISOLINUX/$module"
  fi
done
test -s "$HOST_ISOLINUX/isolinux.bin"
test -s "$HOST_ISOLINUX/vesamenu.c32"

lb build
mkdir -p "$ROOT/build/images"
find "$WORK" -maxdepth 1 -type f -name '*.iso' -exec cp -v {} "$ROOT/build/images/aetheros-desktop-amd64.iso" \;
test -s "$ROOT/build/images/aetheros-desktop-amd64.iso"
sha256sum "$ROOT/build/images/aetheros-desktop-amd64.iso" > "$ROOT/build/images/aetheros-desktop-amd64.iso.sha256"
echo "AetherOS desktop ISO: $ROOT/build/images/aetheros-desktop-amd64.iso"
