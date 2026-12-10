# AETHER-VM Ω³ requirements audit

Status vocabulary: Implemented = executable code exists; Partial = configuration, preflight, or scaffold exists; Missing = no integrated implementation; Hardware-gated = target hardware validation required. A file existing is not runtime proof.

| Requirement | Status | Evidence / gap |
|---|---|---|
| QEMU/KVM | Partial | QEMU launcher; KVM selected when /dev/kvm usable. No full manager/libvirt. |
| GitHub TCG fallback | Implemented for CI smoke | Portable workflow uses TCG. |
| Gaming mode | Partial | Prerequisite checker only; no session manager. |
| Meta-agent loop | Partial | Read-only telemetry; no safe analyse/approve/apply loop. |
| Custom Linux | Partial | Buildroot x86_64 scaffold; no booted image evidence. |
| eBPF observation | Partial | bpftrace probe; no signed BPF loader/production pipeline. |
| GPU passthrough | Partial/hardware-gated | Read-only VFIO/IOMMU preflight; no guest validation. |
| OS plane | Partial | Buildroot config; no full desktop/immutable root. |
| Real-time | Partial | RT fragments and measurement; target kernel/latency unproven. |
| Developer SDK | Partial | Devcontainer; no complete preinstalled SDK image. |
| AI runtime | Partial | Backend checks and Ollama profile; no inference tests. |
| Agent orchestration | Partial | Allowlisted SQLite jobs; sandbox/approval incomplete. |
| CPU workers | Partial | Local queue baseline; no cgroups/NUMA/RT worker pool. |
| GPU workers | Partial | Detection only; no GPU scheduler. |
| Gaming | Partial | Checks only; Proton/Steam/Gamescope not deployed. |
| Storage | Partial | qcow2/virtio and io_uring config; no service benchmark. |
| Network | Partial | virtio-net/user networking; no vhost/vDPA/SR-IOV dataplane. |
| Security | Partial | SBOM and preflights; boot-chain enforcement absent. |
| Observability | Partial | Compose services; no app exporters/dashboards/alerts. |
| Meta control | Partial | Read-only observer; no closed-loop actuation. |
| Recovery | Partial | QMP snapshots; backup/restore gates added, not yet target-tested. |
| Benchmark | Partial | CPU/storage/RT subset; GPU/AI/network/frame pacing incomplete. |
| Supply chain | Partial | CycloneDX SBOM; Sigstore/SLSA provenance incomplete. |
| Multi-arch | Missing | ARM64/RISC-V configs and boot tests absent. |
| GitHub CI/CD | Partial | Portable, OS, agent, AI, benchmark, SBOM and self-hosted GPU; KVM workflow added. |
| Bare metal | Hardware-gated | Self-hosted workflow scaffold; no host proof. |
| Digital twin | Partial | QEMU snapshots; deterministic replay absent. |
| Desktop/web UI | Partial | Small host/job dashboard; no complete desktop/console/app centre. |
| Microsoft apps | Missing | No app/PWA launcher or Windows compatibility integration. |
| Browser | Partial | Chromium/Firefox isolated-profile launcher; policies/PWA missing. |
| Engineering/BIM/CAD | Partial | Debian package install profile; no validated workspace. |
| API security | Partial | Loopback-only; authentication/authorization/CSRF/audit unfinished. |

Do not label a plane production-ready from a directory, config key, README, or syntax check. Portable CI cannot prove KVM, VFIO, GPU, hard real-time, TPM or Secure Boot.
