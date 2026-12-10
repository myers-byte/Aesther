# AETHER architecture registry

The canonical 20-plane and 20-technology registries are implemented in src/aether/architecture.py and exposed through /api/architecture. Runtime status and evidence are exposed through /api/coverage.

| Plane | Current evidence | Status |
|---|---|---|
| Linux OS | Buildroot x86_64 systemd image and Debian live workstation build | Partial |
| Real-time kernel | PREEMPT_RT config fragment; no hardware latency acceptance | Hardware gate |
| Developer SDK | Python package, Makefile, CI | Partial |
| AI runtime | Ollama CPU Compose profile with authenticated local prompt/status API; model and benchmark acceptance pending | Partial |
| Agent orchestration | SQLite jobs, NATS JetStream dispatch to read-only agent/CPU/GPU workers, meta-agent observer | Partial |
| CPU workers | Host telemetry, cgroup resource advisory, worker queue | Partial |
| GPU workers | CPU fallback plus opt-in NVIDIA CUDA/cuDNN container and device reservation | Hardware gate |
| Gaming | Gaming preflight and guarded VFIO launcher | Partial |
| Storage | qcow2 create, offline snapshot and restore utility | Partial |
| Network | QEMU user networking and optional NATS/Redis infrastructure | Partial |
| Security | Bearer token, Host/Origin checks, Rego policy example, audit | Partial |
| Observability | Prometheus metrics and optional Grafana/Loki/Tempo/OTel | Partial |
| Meta-control | Observe/analyse/propose/simulate; no automatic host mutation | Partial |
| Recovery | Offline snapshot and pre-restore backup | Partial |
| Benchmarks | QEMU smoke and RT test scripts; regression gates incomplete | Partial |
| Supply chain | SBOM and provenance workflow; unsigned OS image | Partial |
| Multi-architecture | QEMU system and user-mode emulation selections | Partial |
| CI/CD | Python CI, OS build/boot, desktop, QEMU and supply-chain workflows | Partial |
| Bare metal | Host-side QEMU/KVM execution | Partial |
| Digital twin | Meta-agent simulation only; no validated hardware twin | Planned |

A directory, dependency declaration or README is not proof of an operational subsystem.
