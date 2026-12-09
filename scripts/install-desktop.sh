#!/usr/bin/env bash
set -euo pipefail
if [[ ! -r /etc/os-release ]]; then echo "Cannot identify Linux distribution" >&2; exit 1; fi
. /etc/os-release
if [[ "${ID:-}" != "debian" && "${ID_LIKE:-}" != *debian* && "${ID:-}" != "ubuntu" ]]; then
  echo "AetherOS desktop profile currently supports Debian/Ubuntu derivatives only." >&2; exit 2
fi
if [[ $EUID -ne 0 ]]; then exec sudo "$0" "$@"; fi
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends systemd-sysv xfce4 xfce4-terminal lightdm firefox-esr network-manager pipewire wireplumber qemu-system-x86 qemu-utils virt-manager python3 python3-venv git curl
systemctl enable NetworkManager
systemctl enable lightdm
install -d -m 0755 /etc/skel/.config/autostart
cat > /etc/skel/.config/autostart/aether-control.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Aether Control Center
Exec=firefox --new-window http://127.0.0.1:8787
X-GNOME-Autostart-enabled=true
EOF
echo "AetherOS desktop packages installed. Install the Aether repository and enable its control API service separately."
