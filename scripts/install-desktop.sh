#!/usr/bin/env bash
set -euo pipefail
if [[ ! -r /etc/os-release ]]; then echo "Cannot identify Linux distribution" >&2; exit 1; fi
. /etc/os-release
if [[ "${ID:-}" != "debian" && "${ID_LIKE:-}" != *debian* && "${ID:-}" != "ubuntu" ]]; then
  echo "AetherOS desktop profile currently supports Debian/Ubuntu derivatives only." >&2; exit 2
fi
if [[ $EUID -ne 0 ]]; then exec sudo "$0" "$@"; fi
export DEBIAN_FRONTEND=noninteractive
BROWSER_PACKAGE=firefox-esr
if [[ "${ID:-}" == "ubuntu" ]]; then BROWSER_PACKAGE=firefox; fi
apt-get update
apt-get install -y --no-install-recommends systemd-sysv xfce4 xfce4-terminal lightdm "$BROWSER_PACKAGE" network-manager pipewire wireplumber qemu-system-x86 qemu-utils virt-manager python3 python3-venv python3-pip git curl
systemctl enable NetworkManager
systemctl enable lightdm
echo "AetherOS desktop packages installed."
echo "Clone https://github.com/myers-byte/Aesther into the desktop user's home directory."
echo "Run bash scripts/start-desktop.sh to launch the local control API and dashboard."
