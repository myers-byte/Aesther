#!/usr/bin/env bash
# Run the AETHER Control Center and an ARM64 AetherOS guest on Android with Termux.
# No root is needed. Everything stays in Termux's private storage.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOME_DIR="${AETHER_HOME:-$HOME/.aether}"
VENV="$HOME_DIR/venv"
IMAGES="$HOME_DIR/images"
TOKEN_FILE="$HOME_DIR/operator-token"
FILES=(aetheros-arm64-Image aetheros-arm64-rootfs.ext4.gz aether-microkernel-arm64.elf
  aether-lattice-arm64.elf aether-lattice-guest-arm64.elf)
RELEASES="${AETHER_RELEASES:-https://github.com/myers-byte/Aesther/releases}"

fail() { echo "aether: $*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: bash scripts/android-termux.sh COMMAND

  setup    Install packages and the control plane (first run)
  image [FOLDER]
           Install the ARM64 AetherOS image from the latest release, or from a
           folder that already holds the release's arm64 files
  start    Start the Control Center on http://127.0.0.1:8787
  token    Print the operator token to paste into the dashboard
  test     Test this phone and save a signed report (about 30 minutes; keep it charging)
  status   Show what is installed and ready
EOF
}

setup() {
  if command -v pkg >/dev/null 2>&1; then
    pkg install -y python qemu-system-aarch64-headless qemu-utils curl openssl-tool
  fi
  command -v python3 >/dev/null 2>&1 || fail "python3 is not installed"
  mkdir -p "$HOME_DIR" "$IMAGES"
  chmod 700 "$HOME_DIR"
  [[ -x "$VENV/bin/python" ]] || python3 -m venv "$VENV"
  "$VENV/bin/python" -m pip install --quiet "$ROOT"
  if [[ ! -s "$TOKEN_FILE" ]]; then
    (umask 077; python3 -c 'import secrets; print(secrets.token_hex(32))' > "$TOKEN_FILE")
  fi
  echo "Setup complete. Next: image, then start."
}

image() {
  mkdir -p "$IMAGES"
  local base="$RELEASES/latest/download" name
  if [[ -n "${1:-}" ]]; then
    [[ -d "$1" ]] || fail "no such folder: $1"
    base="file://$(cd "$1" && pwd)"
  fi
  cd "$IMAGES"
  fetch() {
    curl --fail --location --retry 3 --output "$1.part" "$base/$1" \
      || fail "could not download $1. The latest release may not include ARM64 images yet: $RELEASES"
  }
  fetch aetheros-arm64-SHA256SUMS
  # Releases before 0.6.0 have no hypervisor. Everything else must be there.
  local files=("${FILES[@]:0:2}")
  for name in "${FILES[@]:2}"; do
    if awk -v file="$name" '$2 == file {found = 1} END {exit !found}' aetheros-arm64-SHA256SUMS.part; then files+=("$name")
    else echo "This release does not include $name, so its test will be skipped"; fi
  done
  for name in "${files[@]}"; do fetch "$name"; done
  mv aetheros-arm64-SHA256SUMS.part aetheros-arm64-SHA256SUMS
  for name in "${files[@]}"; do
    local expected actual
    expected="$(awk -v file="$name" '$2 == file {print $1}' aetheros-arm64-SHA256SUMS)"
    actual="$(sha256sum "$name.part" | cut -d' ' -f1)"
    [[ -n "$expected" && "$expected" == "$actual" ]] || fail "checksum mismatch for $name; nothing was installed"
  done
  mv aetheros-arm64-Image.part Image
  for name in "${files[@]:2}"; do mv "$name.part" "$name"; done
  gzip -dc aetheros-arm64-rootfs.ext4.gz.part > rootfs.ext4.part
  mv rootfs.ext4.part rootfs.ext4
  rm -f aetheros-arm64-rootfs.ext4.gz.part
  echo "Verified image installed in $IMAGES"
}

settings() {
  export AETHER_OPERATOR_TOKEN AETHER_DATA_DIR="$HOME_DIR/data" AETHER_BUILD_DIR="$HOME_DIR/build"
  AETHER_OPERATOR_TOKEN="$(cat "$TOKEN_FILE")"
  export AETHER_UI_FILE="$ROOT/ui/index.html" AETHER_STOCHASTICA_DIR="$ROOT/stochastica"
  export AETHER_KERNEL="${AETHER_KERNEL:-$IMAGES/Image}" AETHER_ROOTFS="${AETHER_ROOTFS:-$IMAGES/rootfs.ext4}"
  # Phones have little spare memory; these bound guest admission and can be overridden.
  export AETHER_VM_HOST_MEMORY_RESERVE_MIB="${AETHER_VM_HOST_MEMORY_RESERVE_MIB:-512}"
  export AETHER_VM_FLEET_MAX_MEMORY_MIB="${AETHER_VM_FLEET_MAX_MEMORY_MIB:-2048}"
}

# Runs the same checks a computer runs, on this phone's own processor.
test_phone() {
  [[ -x "$VENV/bin/python" && -s "$TOKEN_FILE" ]] || fail "run setup first"
  command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock || true
  settings
  export AETHER_MICROKERNEL="$IMAGES/aether-microkernel-arm64.elf" AETHER_LATTICE="$IMAGES/aether-lattice-arm64.elf"
  export AETHER_LATTICE_GUEST="$IMAGES/aether-lattice-guest-arm64.elf" PYTHONPATH="$ROOT/src"
  local report="$HOME/aether-termux-report.json"
  "$VENV/bin/python" -m aether.cli qualify run --out "$report" || echo "Something failed; the report says what."
  if [[ -d "$HOME/storage/downloads" ]]; then cp "$report" "$HOME/storage/downloads/" && echo "Copied to Downloads"; fi
}

start() {
  [[ -x "$VENV/bin/python" && -s "$TOKEN_FILE" ]] || fail "run setup first"
  # Keeps Android from suspending the process while the screen is off.
  command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock || true
  settings
  echo "Open http://127.0.0.1:8787 in your browser. Press Ctrl+C to stop."
  exec "$VENV/bin/python" -m aether.api
}

status() {
  check() { if eval "$2"; then echo "ready    $1"; else echo "missing  $1"; fi; }
  echo "architecture: $(uname -m)"
  check "control plane" '[[ -x "$VENV/bin/python" ]]'
  check "operator token" '[[ -s "$TOKEN_FILE" ]]'
  check "ARM64 emulator" 'command -v qemu-system-aarch64 >/dev/null 2>&1'
  check "disk tools" 'command -v qemu-img >/dev/null 2>&1'
  check "AetherOS image" '[[ -s "$IMAGES/Image" && -s "$IMAGES/rootfs.ext4" ]]'
}

case "${1:-}" in
  setup) setup ;;
  image) image "${2:-}" ;;
  start) start ;;
  test) test_phone ;;
  token) [[ -s "$TOKEN_FILE" ]] && cat "$TOKEN_FILE" || fail "run setup first" ;;
  status) status ;;
  *) usage; [[ -z "${1:-}" || "$1" == help || "$1" == --help ]] || exit 2 ;;
esac
