# AETHER architecture map

| Plane | Current implementation | Status |
|---|---|---|
| Linux OS | Buildroot x86_64 external tree, systemd service | Development baseline |
| Real-time kernel | PREEMPT config fragment; no PREEMPT_RT patch/measurement | Hardware/build gate |
| Developer SDK | Python package, Makefile, CI | Partial |
| AI runtime | Not integrated | Planned |
| Agent orchestration | Read-only allowlisted job worker and deterministic meta assessor | Partial |
| CPU workers | Host telemetry and background worker | Partial |
| GPU workers | No compute backend | Hardware/planned |
| Gaming | No integrated runtime | Planned |
| Storage | qcow2 disk create and offline copy snapshot | Partial |
| Network | QEMU user-mode virtio NIC | Baseline |
| Security | Loopback API, capability allowlist, local audit | Baseline |
| Observability | Host API and Prometheus metrics | Baseline |
| Meta-control | Observe/analyse/propose/simulate, no autonomous apply | Partial |
| Recovery | Offline disk-copy snapshot | Partial |
| Benchmarks | No acceptance suite | Planned |
| Supply chain | CycloneDX workflow and local Syft script; unsigned | Partial |
| Multi-architecture | x86_64 only | Planned |
| CI/CD | Python tests, OS build and SBOM workflows | Partial |
| Bare metal | QEMU host execution | Partial |
| Digital twin | No validated digital twin | Planned |

A component is not considered operational merely because a directory or design document exists. See docs/PLATFORM-STATUS.md.
