#!/usr/bin/env bash
set -euo pipefail
usage() { echo "Usage: $0 USER_DATA_DIRECTORY [OUTPUT_ISO]" >&2; echo "Directory must contain user-data; meta-data and network-config are optional." >&2; }
if [[ $# -lt 1 || $# -gt 2 ]]; then usage; exit 2; fi
SOURCE_DIR="$(realpath -e -- "$1")"
[[ -d "$SOURCE_DIR" ]] || { echo "Cloud-init source must be a directory" >&2; exit 2; }
USER_DATA="$SOURCE_DIR/user-data"
META_DATA="$SOURCE_DIR/meta-data"
NETWORK_CONFIG="$SOURCE_DIR/network-config"
for input in "$USER_DATA" "$META_DATA" "$NETWORK_CONFIG"; do
  [[ ! -L "$input" ]] || { echo "Refusing symlink input: $input" >&2; exit 2; }
done
[[ -f "$USER_DATA" && -s "$USER_DATA" ]] || { echo "Required non-empty user-data file is missing" >&2; exit 2; }
user_bytes="$(wc -c < "$USER_DATA")"
(( user_bytes <= 262144 )) || { echo "user-data exceeds 256 KiB" >&2; exit 2; }
if [[ -e "$NETWORK_CONFIG" ]]; then
  [[ -f "$NETWORK_CONFIG" ]] || { echo "network-config must be a regular file" >&2; exit 2; }
  network_bytes="$(wc -c < "$NETWORK_CONFIG")"
  (( network_bytes <= 65536 )) || { echo "network-config exceeds 64 KiB" >&2; exit 2; }
fi
if [[ -e "$META_DATA" ]]; then
  [[ -f "$META_DATA" ]] || { echo "meta-data must be a regular file" >&2; exit 2; }
  meta_bytes="$(wc -c < "$META_DATA")"
  (( meta_bytes <= 16384 )) || { echo "meta-data exceeds 16 KiB" >&2; exit 2; }
fi
OUTPUT="${2:-${AETHER_CLOUD_INIT_OUTPUT:-$PWD/build/cloud-init/seed.iso}}"
OUTPUT_PARENT="$(dirname "$OUTPUT")"
mkdir -p "$OUTPUT_PARENT"
OUTPUT_PARENT="$(realpath -e -- "$OUTPUT_PARENT")"
OUTPUT="$OUTPUT_PARENT/$(basename "$OUTPUT")"
case "$OUTPUT" in
  "$SOURCE_DIR"/*) echo "Output ISO must be outside the cloud-init input directory" >&2; exit 2 ;;
esac
[[ ! -L "$OUTPUT" ]] || { echo "Refusing to replace symlink output: $OUTPUT" >&2; exit 2; }
[[ ! -d "$OUTPUT" ]] || { echo "Output ISO path must not be a directory" >&2; exit 2; }
command -v cloud-localds >/dev/null 2>&1 || { echo "cloud-localds is required (Debian/Ubuntu: apt install cloud-image-utils)" >&2; exit 127; }
TEMP_DIR="$(mktemp -d "$OUTPUT_PARENT/.aether-cloud-init.XXXXXX")"
trap 'rm -rf "$TEMP_DIR"' EXIT
if [[ -f "$META_DATA" ]]; then
  META_SOURCE="$META_DATA"
else
  cat > "$TEMP_DIR/meta-data" <<EOF
instance-id: iid-aether-$(basename "$SOURCE_DIR" | tr -cs 'A-Za-z0-9.-' '-')
local-hostname: aether-guest
EOF
  META_SOURCE="$TEMP_DIR/meta-data"
fi
ARGS=()
if [[ -f "$NETWORK_CONFIG" ]]; then ARGS+=(--network-config="$NETWORK_CONFIG"); fi
cloud-localds "${ARGS[@]}" "$TEMP_DIR/seed.iso" "$USER_DATA" "$META_SOURCE"
[[ -s "$TEMP_DIR/seed.iso" ]] || { echo "cloud-localds produced an empty seed image" >&2; exit 1; }
mv -f -- "$TEMP_DIR/seed.iso" "$OUTPUT"
echo "Cloud-init NoCloud seed created: $OUTPUT"
