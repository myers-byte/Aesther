#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$ROOT/build/aetheros-live"
if [[ $EUID -ne 0 ]]; then echo "Run with sudo: sudo bash os/debian-live/build.sh" >&2; exit 2; fi
command -v lb >/dev/null || { echo "Install live-build first (apt install live-build debootstrap squashfs-tools xorriso)" >&2; exit 127; }
rm -rf "$WORK"
mkdir -p "$WORK/config/package-lists" "$WORK/config/archives" "$WORK/config/includes.chroot/opt/aesther" "$WORK/config/includes.chroot/etc/skel/.config/autostart"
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
# live-build's binary syslinux stage resolves boot files inside its build
# environment. Host-only symlinks are not visible there; stage real files in
# includes.chroot so both the build chroot and generated image have the assets.
ISOLINUX_BIN="$(dpkg -L isolinux 2>/dev/null | grep -E '/isolinux[.]binif [[ -z "$ISOLINUX_BIN" || ! -s "$ISOLINUX_BIN" ]]; then
  echo "Required BIOS bootloader isolinux.bin was not found; install isolinux" >&2
  exit 4
fi
if [[ -z "$VESAMENU" || ! -s "$VESAMENU" ]]; then
  echo "Required BIOS menu module vesamenu.c32 was not found; install syslinux-common" >&2
  exit 4
fi
CHROOT_ISOLINUX="$WORK/config/includes.chroot/root/isolinux"
mkdir -p "$CHROOT_ISOLINUX"
install -m 0644 "$ISOLINUX_BIN" "$CHROOT_ISOLINUX/isolinux.bin"
install -m 0644 "$VESAMENU" "$CHROOT_ISOLINUX/vesamenu.c32"
for module in ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32 hdt.c32; do
  MODULE_PATH="$(dpkg -L syslinux-common 2>/dev/null | grep -F "/modules/bios/$module" | head -n 1)"
  if [[ -n "$MODULE_PATH" && -s "$MODULE_PATH" ]]; then
    install -m 0644 "$MODULE_PATH" "$CHROOT_ISOLINUX/$module"
  fi
done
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
lb config --ignore-system-defaults --mode debian --distribution bookworm --architectures amd64 --keyring-packages debian-archive-keyring --initsystem systemd --binary-images iso-hybrid --debian-installer false --archive-areas "main contrib non-free-firmware" --mirror-bootstrap https://deb.debian.org/debian --mirror-chroot https://deb.debian.org/debian --mirror-binary https://deb.debian.org/debian --mirror-chroot-security https://security.debian.org/debian-security --mirror-binary-security https://security.debian.org/debian-security --security false --bootappend-live "boot=live components username=aether hostname=aetheros console=ttyS0,115200n8"
lb build
mkdir -p "$ROOT/build/images"
find "$WORK" -maxdepth 1 -type f -name '*.iso' -exec cp -v {} "$ROOT/build/images/aetheros-desktop-amd64.iso" \;
test -s "$ROOT/build/images/aetheros-desktop-amd64.iso"
sha256sum "$ROOT/build/images/aetheros-desktop-amd64.iso" > "$ROOT/build/images/aetheros-desktop-amd64.iso.sha256"
echo "AetherOS desktop ISO: $ROOT/build/images/aetheros-desktop-amd64.iso"
 | head -n 1)"
VESAMENU="$(dpkg -L syslinux-common 2>/dev/null | grep -F '/modules/bios/vesamenu.c32' | head -n 1)"
if [[ -z "$ISOLINUX_BIN" || ! -s "$ISOLINUX_BIN" ]]; then
  echo "Required BIOS bootloader isolinux.bin was not found; install isolinux" >&2
  exit 4
fi
if [[ -z "$VESAMENU" || ! -s "$VESAMENU" ]]; then
  echo "Required BIOS menu module vesamenu.c32 was not found; install syslinux-common" >&2
  exit 4
fi
CHROOT_ISOLINUX="$WORK/config/includes.chroot/root/isolinux"
mkdir -p "$CHROOT_ISOLINUX"
install -m 0644 "$ISOLINUX_BIN" "$CHROOT_ISOLINUX/isolinux.bin"
install -m 0644 "$VESAMENU" "$CHROOT_ISOLINUX/vesamenu.c32"
for module in ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32 hdt.c32; do
  MODULE_PATH="$(dpkg -L syslinux-common 2>/dev/null | awk -v name="/modules/bios/$module" 'index($0, name) {print; exit}')"
  if [[ -n "$MODULE_PATH" && -s "$MODULE_PATH" ]]; then
    install -m 0644 "$MODULE_PATH" "$CHROOT_ISOLINUX/$module"
  fi
done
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
lb config --ignore-system-defaults --mode debian --distribution bookworm --architectures amd64 --keyring-packages debian-archive-keyring --initsystem systemd --binary-images iso-hybrid --debian-installer false --archive-areas "main contrib non-free-firmware" --mirror-bootstrap https://deb.debian.org/debian --mirror-chroot https://deb.debian.org/debian --mirror-binary https://deb.debian.org/debian --mirror-chroot-security https://security.debian.org/debian-security --mirror-binary-security https://security.debian.org/debian-security --security false --bootappend-live "boot=live components username=aether hostname=aetheros console=ttyS0,115200n8"
lb build
mkdir -p "$ROOT/build/images"
find "$WORK" -maxdepth 1 -type f -name '*.iso' -exec cp -v {} "$ROOT/build/images/aetheros-desktop-amd64.iso" \;
test -s "$ROOT/build/images/aetheros-desktop-amd64.iso"
sha256sum "$ROOT/build/images/aetheros-desktop-amd64.iso" > "$ROOT/build/images/aetheros-desktop-amd64.iso.sha256"
echo "AetherOS desktop ISO: $ROOT/build/images/aetheros-desktop-amd64.iso"
