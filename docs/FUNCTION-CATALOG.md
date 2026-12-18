# AETHER-VM Ω³ function catalogue

Status terms: **implemented** means repository code exists and is exercised; **partial** means a bounded path exists; **hardware-gated** requires a matching host; **planned** is not an operational feature.

| Function | Purpose / input | Output | Command or API | Dependencies | Security |
|---|---|---|---|---|---|
| Host health | Host snapshot | JSON capabilities/telemetry | GET `/api/host` | Python API, procfs | Read-only |
| Capability discovery | Detect KVM, VFIO, GPU, BPF, TPM | Capability JSON | GET `/api/capabilities` | Host devices/tools | Read-only |
| Resource inspection | cgroup v2 CPU/memory/cpuset | JSON resource snapshot | GET `/api/resources` | cgroup v2 | Read-only |
| CPU topology | Online/allowed CPUs, physical cores, SMT siblings, capacity clusters, cache sharing and NUMA | Topology and advisory placement guidance | GET `/api/topology` | Linux sysfs | Read-only; no affinity changes |
| CPU placement simulation | Workload class, vCPU count, SMT and memory contract | Feasibility and explainable CPU placement proposal | POST `/api/placement/plan` | CPU topology and cgroup v2 observations | Authenticated, simulation-only; no host actuation |
| CPU ISA discovery | Per-CPU flags/features intersected across allowed CPUs | Safe common ISA capability list | GET `/api/cpu/features` | Linux procfs | Read-only; no instruction dispatch |
| Architecture registry | 20 plane catalogue | JSON registry | GET `/api/architecture` | Python | Read-only |
| Coverage audit | Evidence-based implementation status | JSON matrix/counts | GET `/api/coverage` | Python | Read-only |
| Job queue | Submit bounded read-only job kinds | Job ID/status | POST `/api/jobs` | SQLite, operator token | Authenticated |
| Action request | Queue allowlisted host/VM/gaming/meta request | Audit + queue record | POST `/api/actions` | SQLite, operator token | Authenticated; no privileged executor |
| VM preflight | Check QEMU/disk/KVM | Readiness JSON | `make host-check`; job `vm_preflight` | QEMU tools | Read-only |
| VM launch | Start x86_64 QCOW2 | QEMU process | `make vm-run` | QEMU, bootable disk; KVM or TCG | Host operator |
| Multi-arch VM | Select x86_64/aarch64/riscv64 QEMU | QEMU process | `make vm-multiarch` | Architecture-specific QEMU | Host operator |
| Snapshot/restore | Create, verify and restore QCOW2 snapshots | Backup manifest/disk | `make vm-snapshot-create NAME=x`; `make vm-snapshot-restore NAME=x` | qemu-img, stopped VM | Destructive restore gated |
| OS build | Build x86_64 Buildroot image | Kernel/rootfs artifacts | `make os` | Buildroot, compiler toolchain | Build only |
| Desktop ISO | Build Debian XFCE live ISO | ISO + SHA-256 | Desktop Actions workflow | live-build, xorriso, QEMU | Build only |
| Meta observation | Observe and simulate policy proposals | JSONL audit records | `make meta-once` / `make meta` | Python, procfs | Observe-only |
| Agent tool task | Execute bounded read-only tool | JetStream result event | Publish to `aether.agent.tasks` | NATS JetStream | Default deny; privileged actions never execute |
| CPU task | SHA-256, bounded integer sum or ONNX inference on CPUExecutionProvider | JetStream result event | Publish to `aether.cpu.tasks` | NATS JetStream, CPU worker | Non-root, read-only container |
| Gaming preflight | Inspect Vulkan/GameMode tools | Readiness report | `make gaming` | Host graphics stack | Read-only |
| Gaming VM | Launch guest; optional explicit VFIO devices | QEMU process | `make gaming-vm` | KVM, QCOW2, VFIO/IOMMU for passthrough | Operator-controlled; no auto-bind |
| RT benchmark | Verify RT kernel and run cyclictest | Latency log artifact | `make rt-bench` | PREEMPT_RT, rt-tests, sudo | Hardware-gated |
| Observability | Start metrics/log/trace stack | Local dashboards/endpoints | `make compose-observability` | Docker Compose | Loopback-only |
| Agent service | Start NATS orchestrator | Agent consumer | `make compose-agents` | Docker, NATS | Restricted container |
| CPU worker service | Start CPU queue consumer | CPU worker | `make compose-workers` | Docker, NATS | Restricted container |
| AI CPU runtime | Start Ollama | Local inference endpoint | `make compose-ai` | Docker, model download | Loopback-only |
| Security verification | Inspect host security capabilities | Capability report | `make host-check` | Host tools/devices | Read-only |
| Supply-chain SBOM | Generate SPDX and provenance attestation | SBOM artifact/attestation | Supply-chain Actions workflow | Syft action, GitHub OIDC | CI identity scoped |

Not yet available as operational functions: GPU inference worker (retired; CPU-only inference is intentional), Cloud Hypervisor/Firecracker lifecycle, SR-IOV/MIG slicing, signed OS update/rollback, TPM quote verification, remote console, native Microsoft desktop apps, full CAD/BIM installation orchestration and QEMU snapshot-replay digital twin.
