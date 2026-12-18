# AETHER-VM Ω³ engine registry

| Engine | Role / implementation | Status | CLI / API | UI surface | Fallback |
|---|---|---|---|---|---|
| VM engine | QEMU QCOW2 launcher, snapshots, QMP smoke | Partial | `make vm-run`, `make vm-multiarch` | Virtualization | TCG |
| OS engine | Buildroot x86_64 + Debian live XFCE pipeline | Partial | `make os` | AetherOS | Debian live target |
| UI engine | Python control API + browser dashboard | Implemented for local control | `make api`, GET `/api/*` | Control Center | JSON API |
| Browser engine | Firefox in desktop profile, external links | Partial | Desktop installer | Apps | Chromium/Edge manual install |
| Microsoft app engine | Microsoft 365 web launch links | Partial | Dashboard links | Apps | LibreOffice/OnlyOffice documented |
| Developer engine | Python API, devcontainer, compiler packages | Partial | `make install` | Developer docs | Host toolchain |
| Engineering engine | CAD/scientific package guidance | Planned | Manual install | Apps/docs | FreeCAD/Blender/KiCad packages where available |
| Architecture/BIM engine | BIM/IFC tooling direction | Planned | Not yet wired | Architecture docs | Manual package install |
| AI engine | Ollama CPU Compose profile | Partial | `make compose-ai` | AI | CPU fallback |
| Agent engine | NATS JetStream allowlisted tool orchestrator | Partial | `make compose-agents` | AI & Agents | Local read-only tools |
| CPU worker engine | NATS bounded task consumer | Partial | `make compose-workers` | Workers | Host Python |
| CPU topology engine | Read-only sysfs topology, capacity-cluster, cache and NUMA discovery | Implemented | GET `/api/topology` | CPU topology | Unknown fields omitted |
| CPU ISA and placement engine | Cross-core ISA feature intersection and explainable simulation-only workload placement | Implemented for observation/simulation | GET `/api/cpu/features`, POST `/api/placement/plan` | CPU topology / Placement planner | No instruction dispatch or host actuation |
| Gaming engine | Gaming preflight + QEMU guest/VFIO path | Partial | `make gaming`, `make gaming-vm` | Workers & Gaming | TCG/emulated display |
| Real-time engine | Linux RT config fragment + cyclictest runner | Hardware-gated | `make rt-bench` | Operations/docs | Standard kernel |
| Security engine | Bearer-token local operations, default-deny queues, host checks | Partial | `make host-check` | Security | Read-only mode |
| Observability engine | Prometheus/Grafana/Loki/Tempo/OTel Compose | Partial | `make compose-observability` | Security/telemetry | JSON logs |
| Benchmark engine | QEMU TCG/QMP smoke, cyclictest, existing benchmark docs | Partial | CI + `make rt-bench` | Operations | Portable TCG |
| Backup engine | QCOW2 snapshot/checksum/restore | Implemented for VM disks | `make vm-snapshot-*` | Operations | Offline copy |
| Update engine | No transactional updater yet | Planned | Not available | OS docs | Rebuild image |
| Meta-tuning engine | Evidence-first observe/simulate/propose loop; no actuation | Partial | `make meta` | Operations | Observe-only |
| Supply-chain engine | SPDX SBOM + GitHub provenance workflow | Partial | Actions workflow | CI | Manual SBOM |
| Multi-arch engine | QEMU system emulators for three architectures | Partial | `make vm-multiarch` | Virtualization | x86_64 QEMU |

A status is a repository implementation claim only. It is not proof that a host package is installed, a service is running, or hardware has passed acceptance.
