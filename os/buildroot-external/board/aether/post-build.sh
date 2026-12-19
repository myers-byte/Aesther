#!/bin/sh
# Enable the AETHER control plane and QEMU guest agent in every Buildroot image.
# Buildroot's rootfs overlay copies unit files but does not infer that they
# should be enabled merely from their [Install] sections.
set -eu

TARGET_DIR="${1:?Buildroot post-build hook requires TARGET_DIR}"
UNIT_DIR="$TARGET_DIR/etc/systemd/system"
WANTS_DIR="$UNIT_DIR/multi-user.target.wants"

for unit in aether-control.service qemu-guest-agent.service; do
    if [ ! -s "$UNIT_DIR/$unit" ]; then
        echo "Required systemd unit is missing: $UNIT_DIR/$unit" >&2
        exit 1
    fi
done

install -d "$WANTS_DIR"
ln -sfn "../aether-control.service" "$WANTS_DIR/aether-control.service"
ln -sfn "../qemu-guest-agent.service" "$WANTS_DIR/qemu-guest-agent.service"

for unit in aether-control.service qemu-guest-agent.service; do
    [ -L "$WANTS_DIR/$unit" ] || {
        echo "Failed to enable required systemd unit: $unit" >&2
        exit 1
    }
done

echo "Enabled AETHER control plane and QEMU guest agent systemd units."
