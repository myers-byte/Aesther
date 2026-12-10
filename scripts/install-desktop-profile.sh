#!/usr/bin/env bash
set -euo pipefail
command -v apt-get >/dev/null || { echo 'Debian/Ubuntu profile only.' >&2; exit 2; }
[[ $EUID -eq 0 ]] || { echo 'Run with sudo inside a disposable guest.' >&2; exit 2; }
apt-get update
apt-get install -y xfce4 xfce4-terminal thunar firefox-esr network-manager dbus-x11 xorg
echo 'Installed basic XFCE/X11 desktop. This is not yet part of the Buildroot image.'
