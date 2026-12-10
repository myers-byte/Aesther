# AETHER-VM Ω³

AETHER-VM is an evolving Linux virtualization and systems-engineering platform. The current branch contains a working development control-plane baseline, not a finished production hypervisor distribution.

## Current operational baseline

- Local Python API and dashboard at http://127.0.0.1:8787
- Host telemetry, QEMU preflight and Prometheus metrics
- SQLite allowlisted background job executor
- QEMU x86_64 VM start/stop/pause/resume, KVM when accessible and TCG fallback
- qcow2 disk creation and offline disk-copy snapshots
- Deterministic meta assessment with simulation-only proposals
- Local application audit log and fixed capability policy
- Buildroot x86_64 package and systemd service
- GitHub CI, OS image build and CycloneDX SBOM workflows

## Quick start

Install Python 3.11+, pytest and QEMU (qemu-system-x86 and qemu-utils). Then:

    python3 -m pip install -e '.[dev]'
    make verify
    make preflight
    make api

Open http://127.0.0.1:8787. Create a disk, install or attach a bootable OS image separately, then start the VM. A blank qcow2 disk is not a bootable operating system.

Use the dashboard for VM lifecycle, offline snapshots, meta assessment and audit inspection. Use make sbom on a machine with Syft installed to generate a local SPDX SBOM.

## Security boundary

The API binds to loopback and refuses non-loopback binding. It has no user authentication or remote authorization; do not expose it to a LAN or the public internet. QEMU is launched with argument arrays, never through a shell. Jobs are fixed read-only task types; host/VM mutation endpoints are direct local operator actions.

## Honest implementation status

See docs/PLATFORM-STATUS.md and architecture/README.md. Cloud Hypervisor, Firecracker, GPU passthrough, AI inference, distributed agent infrastructure, PREEMPT_RT acceptance, multi-architecture OS images, signed boot/update chain and full graphical desktop are not claimed as implemented.
