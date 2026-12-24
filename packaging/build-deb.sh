#!/usr/bin/env bash
# Build aether_<version>_<arch>.deb for amd64 and arm64. The code is the same; the suggested QEMU differs.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/build/packages}"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$ROOT/src/aether/__init__.py")"
# Fixed timestamps make the same commit produce the same package.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || echo 0)}"
mkdir -p "$OUT"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

build() {
  local arch="$1" qemu="$2" tree="$WORK/$1"
  mkdir -p "$tree/DEBIAN" "$tree/usr/lib/aether" "$tree/usr/share/aether" "$tree/usr/share/doc/aether"
  cp -r "$ROOT/src/aether" "$ROOT/src/super_integration.py" "$tree/usr/lib/aether/"
  find "$tree/usr/lib/aether" -name __pycache__ -prune -exec rm -rf {} +
  cp "$ROOT/ui/index.html" "$ROOT/ui/studio.html" "$tree/usr/share/aether/"
  cp -r "$ROOT/stochastica" "$tree/usr/share/aether/"
  cp "$ROOT/LICENSE" "$tree/usr/share/doc/aether/copyright"
  install -D -m 0755 "$ROOT/packaging/aether.sh" "$tree/usr/bin/aether"
  install -D -m 0644 "$ROOT/packaging/aether-control.service" "$tree/usr/lib/systemd/system/aether-control.service"
  install -m 0755 "$ROOT/packaging/postinst" "$ROOT/packaging/prerm" "$ROOT/packaging/postrm" "$tree/DEBIAN/"
  chmod -R u=rwX,go=rX "$tree/usr"
  cat > "$tree/DEBIAN/control" <<CONTROL
Package: aether
Version: $VERSION
Architecture: $arch
Maintainer: myers-byte <myers-byte@users.noreply.github.com>
Section: admin
Priority: optional
Homepage: https://github.com/myers-byte/Aesther
Installed-Size: $(du -sk "$tree/usr" | cut -f1)
Depends: python3 (>= 3.11), adduser, util-linux, procps, qemu-utils, openssl
Recommends: $qemu, swtpm, cloud-image-utils, xz-utils
Suggests: python3-nats
Description: local control plane for QEMU/KVM virtual machines
 Runs, checkpoints and branches virtual machines from a local dashboard and API,
 with a durable job queue and scoped access for automation.
CONTROL
  find "$tree" -exec touch --no-dereference --date="@$SOURCE_DATE_EPOCH" {} +
  dpkg-deb --root-owner-group --build "$tree" "$OUT/aether_${VERSION}_$arch.deb" >/dev/null
  echo "$OUT/aether_${VERSION}_$arch.deb"
}

build amd64 "qemu-system-x86, ovmf"
build arm64 "qemu-system-arm, qemu-efi-aarch64"
