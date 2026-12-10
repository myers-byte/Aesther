# AETHER platform implementation status

## Implemented in source
- Loopback-bound local HTTP control plane and browser dashboard.
- Host telemetry, capability inventory and Prometheus metrics.
- SQLite allowlisted jobs with a background claim/execute/complete worker.
- QEMU x86_64 lifecycle: start, stop, pause, resume, preflight and qcow2 disk creation.
- Offline qcow2 disk-copy snapshots; VM must be stopped.
- Deterministic meta assessment and simulation-only proposals; no autonomous host mutation.
- Local SQLite audit events for job submissions, assessments and VM actions.
- Buildroot x86_64 package and systemd service for the local control plane.
- CI unit tests, shell syntax checks, Buildroot image workflow and CycloneDX SBOM workflow.

## Not represented as complete
- Disk creation does not install a guest OS or prove guest boot.
- Process-signal VM control is a development baseline, not production QMP supervision.
- API rejects non-loopback binding. Remote exposure requires authentication, authorization, CSRF protection and TLS.
- Buildroot image is a development baseline; image build and guest boot must pass independently.
- PREEMPT_RT, GPU/VFIO, TPM/Secure Boot and confidential VMs require hardware and dedicated validation.
- AI inference, signed model registry, distributed queues, multi-architecture images, cloud-hypervisor and Firecracker remain unintegrated.
- SBOM generation is not equivalent to signed provenance or verified reproducible builds.

Run make verify. Python CI is not proof of hardware or OS boot validation.
