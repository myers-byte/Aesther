# AETHER-VM Ω³ requirements audit

Status vocabulary: Implemented = executable integration exists and passes automated tests; Partial = scaffold/config/preflight/incomplete implementation; Missing = no integrated implementation; Hardware-gated = target hardware validation required. A file existing is not runtime proof.

| Requirement | Status | Evidence / gap |
|---|---|---|
| QEMU/KVM | Partial | QEMU launcher; KVM selected when /dev/kvm usable. No full manager/libvirt. |
| GitHub TCG fallback | Implemented for CI smoke | Portable workflow uses TCG. |
| Gaming mode | Partial | Prerequisite checker only; no session manager. |
| Meta-agent loop | Partial | Read-only telemetry; no safe analyse/approve/apply loop. |
| Custom Linux | Partial | Buildroot x86_64/AArch64/RISC-V defconfig scaffold; no booted image evidence. |
| eBPF observation | Partial | bpftrace probe; no signed BPF loader/production pipeline. |
| GPU passthrough | Partial/hardware-gated | Read-only VFIO/IOMMU preflight; no guest validation. |
| OS plane | Partial | Buildroot config; no full desktop/immutable root. |
| Real-time | Partial | RT fragments and measurement; target kernel/latency unproven. |
| Developer SDK | Partial | Devcontainer and guest SDK install profile; not baked into image. |
| AI runtime | Partial | Backend checks and Ollama profile; no inference tests. |
| Agent orchestration | Partial | Allowlisted SQLite jobs and local worker; sandbox/approval incomplete. |
| CPU workers | Partial | Local read-only worker; no cgroups/NUMA/RT pool. |
| GPU workers | Partial | Detection only; no GPU scheduler. |
| Gaming | Partial | Checks only; Proton/Steam/Gamescope not deployed. |
| Storage | Partial | qcow2/virtio and io_uring config; no service benchmark. |
| Network | Partial | virtio-net/user networking; no vhost/vDPA/SR-IOV dataplane. |
| Security | Partial | SBOM, OPA policy example and preflights; boot-chain enforcement absent. |
| Observability | Partial | Compose services; no app exporters/dashboards/alerts. |
| Meta control | Partial | Read-only observer; no closed-loop actuation. |
| Recovery | Partial | QMP snapshots and offline backup/restore scripts; not target-tested. |
| Benchmark | Partial | CPU/storage/RT subset; GPU/AI/network/frame pacing incomplete. |
| Supply chain | Partial | CycloneDX SBOM; Sigstore/SLSA provenance incomplete. |
| Multi-arch | Partial | Buildroot defconfig starting points for x86_64/AArch64/RISC-V; only x86_64 CI build. |
| GitHub CI/CD | Partial | Portable, OS, agent, AI, benchmark, SBOM and self-hosted GPU/KVM workflows. |
| Bare metal | Hardware-gated | Self-hosted workflows; no host proof. |
| Digital twin | Partial | QEMU snapshots; deterministic replay absent. |
| Desktop/web UI | Partial | Small host/job dashboard and XFCE installer; no complete desktop/console/app centre. |
| Microsoft apps | Partial | Microsoft 365 web-app launchers; no native proprietary app integration. |
| Browser | Partial | Chromium/Firefox isolated-profile launcher; kiosk/PWA policy incomplete. |
| Engineering/BIM/CAD | Partial | Debian package install profile; no validated workspace or IFC pipeline. |
| API security | Partial | Loopback-only; authentication/authorization/CSRF/audit unfinished. |

Do not label a plane production-ready from a directory, config key, README, or syntax check. Portable CI cannot prove KVM, VFIO, GPU, hard real-time, TPM or Secure Boot.
