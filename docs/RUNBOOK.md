# Runbook

Create a Python 3.11+ venv, install with `make install`, run `make verify`, then `make api` and open http://127.0.0.1:8787. Run `make host-check` to inspect hardware, `make vm-disk` then `make vm-run` for a QEMU guest. Default accelerator auto chooses KVM if /dev/kvm is usable, otherwise TCG. `make os` builds the Buildroot development image on a Linux build host. Back up VM images before experiments.


## Offline VM recovery

Stop the guest completely before creating or restoring a disk image. Create a standalone, compressed QCOW2 backup with `make vm-snapshot-create NAME=before-upgrade`; inspect integrity with `make vm-snapshot-list`. Restore only after reviewing the snapshot name with `make vm-snapshot-restore NAME=before-upgrade` (the Make target supplies the exact confirmation token). The script refuses a disk with an open file descriptor, verifies SHA-256 and `qemu-img check`, creates a pre-restore backup, and atomically replaces the disk. Store snapshots on a separate protected volume for production recovery; these local backups are not off-host disaster recovery.
