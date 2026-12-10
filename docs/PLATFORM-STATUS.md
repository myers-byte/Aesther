# AETHER platform implementation status

## Implemented in source
- Loopback-bound local HTTP control plane.
- Host telemetry, capability inventory and Prometheus metrics.
- SQLite allowlisted jobs with a background claim/execute/complete worker.
- QEMU x86_64 lifecycle: start, stop, pause, resume, preflight and qcow2 disk creation.
- Offline qcow2 disk-copy snapshots; VM must be stopped.
- Dashboard controls for local VM lifecycle and preflight.
- Unit tests for job execution, safety boundary and VM preflight.

## Not represented as complete
- Disk creation does not install a guest OS or prove guest boot.
- Process-signal VM control is a development baseline, not production QMP supervision.
- API rejects non-loopback binding. Remote exposure requires authentication, authorization, CSRF protection and TLS.
- Buildroot is an x86_64 development baseline, not a signed immutable graphical OS.
- PREEMPT_RT, GPU/VFIO, TPM/Secure Boot and confidential VMs require hardware and dedicated validation.
- AI inference, signed model registry, distributed queues, multi-architecture images, cloud-hypervisor and Firecracker remain unintegrated.

Run make verify. Python CI is not proof of hardware or OS boot validation.
