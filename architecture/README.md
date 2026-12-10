# AETHER architecture map

| Plane | Current implementation | Status |
|---|---|---|
| Linux OS | Buildroot x86_64 external tree | Development baseline |
| Real-time kernel | Config fragment; no validated PREEMPT_RT patch | Hardware/build gate |
| Developer SDK | Python package, Makefile, CI | Partial |
| AI runtime | Not integrated | Planned |
| Agent orchestration | Allowlisted local job worker | Partial |
| CPU workers | Host telemetry and background worker | Partial |
| GPU workers | No compute backend | Hardware/planned |
| Gaming | No integrated runtime | Planned |
| Storage | qcow2 virtual disk support | Partial |
| Network | QEMU user-mode virtio NIC | Baseline |
| Security | Loopback API and allowlisted jobs | Baseline |
| Observability | Host API and Prometheus metrics | Baseline |
| Meta-control | No autonomous policy loop | Planned |
| Recovery | Offline disk-copy snapshot | Partial |
| Benchmarks | No acceptance suite | Planned |
| Supply chain | No signed provenance | Planned |
| Multi-architecture | x86_64 only | Planned |
| CI/CD | Python tests and OS build workflow | Partial |
| Bare metal | QEMU host execution | Partial |
| Digital twin | Not implemented | Planned |

See docs/PLATFORM-STATUS.md for limitations.
