# AETHER-VM Ω³ — Architecture expansion

## Integration rule
The catalogue exposes optional technologies to the control UI, but a catalogue entry is not an installed or enabled feature. Installation and activation require host/guest prerequisites, a dedicated profile, health checks, and explicit operator approval.

## Twenty additions
| Technology | Architectural role | UI surface |
|---|---|---|
| Kata Containers | VM-backed container isolation | Isolation |
| gVisor | Userspace kernel sandbox | Isolation |
| Wasmtime | WASI tool runtime | Agent tools |
| SPIRE/SPIFFE | Workload identity | Security |
| Sigstore Cosign | Artifact signing | Supply chain |
| in-toto | Build-step attestations | Supply chain |
| Syft | SBOM generation | Supply chain |
| Trivy | Vulnerability scanning | Security |
| Cilium | eBPF network policy | Network |
| Envoy | L7 proxy | Network |
| MinIO | S3-compatible artifact storage | Storage |
| ZFS | Checksummed snapshots | Storage/recovery |
| CRIU | Process checkpoint/restore | Recovery |
| DMTCP | Multi-process checkpointing | Recovery |
| OpenTelemetry Collector | Telemetry pipeline | Observability |
| VictoriaMetrics | Metrics storage | Observability |
| Alertmanager | Alert routing | Observability |
| FluxCD | GitOps reconciliation | Deployment |
| K3s | Lightweight Kubernetes | Orchestration |
| WASM Component Model | Portable capability-scoped tool ABI | Developer/agent tools |

## Safety and deployment boundaries
- QEMU TCG is the portable CI baseline. KVM is enabled only when `/dev/kvm` is accessible.
- VFIO is never auto-bound. GPU passthrough needs IOMMU isolation, a compatible host GPU, and a maintenance window.
- PREEMPT_RT is a kernel build/boot property. A userspace script cannot turn a generic kernel into a hard real-time kernel.
- Secure Boot, TPM measurements, dm-verity and LUKS require platform-specific provisioning and key custody.
- Microsoft 365 web applications are launched as browser PWAs; proprietary binaries and licenses are not bundled.
- Privileged actions are not executed by the loopback HTTP API. UI requests create auditable queue records for an explicit host operator.
