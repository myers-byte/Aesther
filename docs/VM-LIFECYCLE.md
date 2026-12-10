# VM lifecycle and snapshots
The QEMU launcher exposes a local Unix QMP socket at build/aether-qmp.sock by default. Use:
```sh
scripts/vm-control.sh status
scripts/vm-control.sh pause
scripts/vm-control.sh resume
scripts/vm-control.sh shutdown
scripts/vm-control.sh snapshot-create clean-install
scripts/vm-control.sh snapshot-list
scripts/vm-control.sh snapshot-restore clean-install
```
QMP access is host-local and effectively privileged. Do not expose the socket over TCP or grant untrusted users access. QEMU internal snapshots require a compatible qcow2 disk and may not work for every external-storage/device configuration. Stop the VM and back up the disk before destructive restore testing.
