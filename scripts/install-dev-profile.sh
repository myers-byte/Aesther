#!/usr/bin/env bash
set -euo pipefail
command -v apt-get >/dev/null || { echo 'Debian/Ubuntu profile only.' >&2; exit 2; }
[[ $EUID -eq 0 ]] || { echo 'Run with sudo inside a guest.' >&2; exit 2; }
apt-get update
apt-get install -y build-essential gcc g++ clang lld cmake ninja-build make git gdb lldb strace python3 python3-pip python3-venv nodejs npm golang rustc cargo default-jdk
echo 'Base SDK installed. VS Code, .NET, PowerShell and vendor toolchains require official repositories/installers.'
