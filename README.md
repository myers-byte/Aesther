# AETHER-VM Ω³

AETHER-VM is an evolving Linux virtualization and systems-engineering platform. The current committed implementation is a development control plane, not a finished production hypervisor distribution.

## Current operational baseline

- Python control API and browser dashboard at http://127.0.0.1:8787
- Host telemetry and preflight
- SQLite allowlisted background jobs
- QEMU x86_64 VM start/stop/pause/resume
- KVM when available or QEMU TCG fallback
- qcow2 disk creation and offline disk-copy snapshots
- Prometheus text metrics at /metrics
- Buildroot x86_64 OS build scaffold with systemd service packaging

## Quick start

Install Python 3.11+, pytest and QEMU (qemu-system-x86 and qemu-utils). Then:

    python3 -m pip install -e '.[dev]'
    make verify
    make preflight
    make api

Open http://127.0.0.1:8787. Create a disk, install or attach a bootable OS image separately, then start the VM. A blank qcow2 disk is not a bootable operating system.

To request KVM explicitly, select KVM in the dashboard or set AETHER_ACCEL=kvm. On hosts without accessible /dev/kvm, use TCG.

## Security boundary

The development API binds to loopback and refuses non-loopback binding. It has no user authentication or remote authorization; do not expose it to a LAN or the public internet. QEMU is launched with argument arrays, never through a shell. The job queue only accepts fixed read-only task types.

## Honest implementation status

See docs/PLATFORM-STATUS.md and architecture/README.md. Cloud Hypervisor, Firecracker, GPU passthrough, AI inference, distributed agent infrastructure, PREEMPT_RT acceptance, multi-architecture OS images, signed boot/update chain and full graphical desktop are not claimed as implemented.
