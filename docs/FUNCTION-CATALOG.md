# AETHER-VM Ω³ function catalogue

Status terms: **implemented** means repository code exists and is exercised; **partial** means a bounded path exists; **hardware-gated** requires a matching host; **planned** is not an operational feature.

| Function | Purpose / input | Output | Command or API | Dependencies | Security |
|---|---|---|---|---|---|
| Host health | Host snapshot | JSON capabilities/telemetry | GET `/api/host` | Python API, procfs | Read-only |
| Capability discovery | Detect KVM, VFIO, GPU, BPF, TPM | Capability JSON | GET `/api/capabilities` | Host devices/tools | Read-only |
| Resource inspection | cgroup v2 CPU/memory/cpuset | JSON resource snapshot | GET `/api/resources` | cgroup v2 | Read-only |
| CPU topology | Online/allowed CPUs, cores, SMT siblings, capacity clusters, cache sharing and NUMA | Topology snapshot and advisory guidance | GET `/api/topology` | Linux sysfs | Read-only |
| CPU placement simulation | Workload class, vCPU count, SMT and memory contract | Feasibility and explainable placement proposal | POST `/api/placement/plan` | CPU topology and cgroup observations | Authenticated; simulation-only, no host actuation |
| CPU ISA discovery | Per-CPU ISA flags intersected across allowed CPUs | Safe common ISA capability list | GET `/api/cpu/features` | Linux procfs | Read-only; no instruction dispatch |
| Architecture registry | 21 plane catalogue | JSON registry | GET `/api/architecture` | Python | Read-only |
| Coverage audit | Evidence-based implementation status | JSON matrix/counts | GET `/api/coverage` | Python | Read-only |
| Job queue | Submit allowlisted jobs and workflows; see [Jobs](JOBS.md) | Job ID/status | POST `/api/jobs`, `/api/workflows` | SQLite, operator or agent token | Authenticated |
| Action request | Queue allowlisted host/VM/gaming/meta request | Audit + queue record | POST `/api/actions` | SQLite, operator token | Authenticated; no privileged executor |
| KubeVirt guest status | Read one allowlisted VM, VMI and CDI DataVolumes | JSON status | GET /api/kubevirt | KubeVirt, CDI, projected service-account token | Bearer-authenticated; namespace Role read-only |
| KubeVirt guest lifecycle | Start, stop or migrate AetherOS VirtualMachine | Accepted lifecycle action | POST /api/kubevirt/start, /api/kubevirt/stop, /api/kubevirt/migrate | KubeVirt subresource API | Bearer-authenticated; narrow Role update on lifecycle subresources |
| KubeVirt installation | Install pinned KubeVirt/CDI and verify KVM schedulable nodes | Operator Ready + schedulable node | make kubevirt-install | K3s 1.35–1.37, x86_64 KVM, curl, SHA-256 | Cluster-admin; privileged namespaces isolated |
| AetherOS KubeVirt guest | Upload verified Debian Live ISO and persistence disk, start VM | Persistent Debian Live VMI | make virtctl-install; make desktop-image; make kubevirt-guest | KubeVirt, CDI, StorageClass, virtctl | Local port-forward; no public upload endpoint |
| VM preflight | Check QEMU/disk/KVM | Readiness JSON | `make host-check`; job `vm_preflight` | QEMU tools | Read-only |
| VM launch | Start x86_64 QCOW2 | QEMU process | `make vm-run` | QEMU, bootable disk; KVM or TCG | Host operator |
| Cloud-init provisioning | Build bounded NoCloud seed from user-data and optional metadata/network config; attach read-only | Seed ISO and configured guest | `make cloud-init-seed DIR=./cloud-init`; `AETHER_CLOUD_INIT_DIR=./cloud-init make vm-run` | cloud-image-utils, cloud-init-enabled guest | Operator-supplied guest configuration |
| Multi-arch VM | Select x86_64/aarch64/riscv64 QEMU | QEMU process | `make vm-multiarch` | Architecture-specific QEMU | Host operator |
| Snapshot/restore | Create, verify and restore QCOW2 snapshots | Backup manifest/disk | `make vm-snapshot-create NAME=x`; `make vm-snapshot-restore NAME=x` | qemu-img, stopped VM | Destructive restore gated |
| OS build | Build x86_64 Buildroot image | Kernel/rootfs artifacts | `make os` | Buildroot, compiler toolchain | Build only |
| Desktop ISO | Build Debian XFCE live ISO | ISO + SHA-256 | Desktop Actions workflow | live-build, xorriso, QEMU | Build only |
| Meta observation | Observe and simulate policy proposals | JSONL audit records | `make meta-once` / `make meta` | Python, procfs | Observe-only |
| Agent tool task | Execute bounded read-only tool | JetStream result event | Publish to `aether.agent.tasks` | NATS JetStream | Default deny; privileged actions never execute |
| CPU task | SHA-256, bounded integer sum or ONNX inference using CPUExecutionProvider | JetStream result event | Publish to `aether.cpu.tasks` | NATS JetStream, CPU worker | Non-root, read-only container |
| Gaming preflight | Inspect Vulkan/GameMode tools | Readiness report | `make gaming` | Host graphics stack | Read-only |
| Gaming VM | Launch guest; optional explicit VFIO devices | QEMU process | `make gaming-vm` | KVM, QCOW2, VFIO/IOMMU for passthrough | Operator-controlled; no auto-bind |
| RT benchmark | Verify RT kernel and run cyclictest | Latency log artifact | `make rt-bench` | PREEMPT_RT, rt-tests, sudo | Hardware-gated |
| Observability | Start metrics/log/trace stack | Local dashboards/endpoints | `make compose-observability` | Docker Compose | Loopback-only |
| Agent service | Start NATS orchestrator | Agent consumer | `make compose-agents` | Docker, NATS | Restricted container |
| CPU worker service | Start CPU queue consumer | CPU worker | `make compose-workers` | Docker, NATS | Restricted container |
| AI CPU runtime | Start Ollama | Local inference endpoint | `make compose-ai` | Docker, model download | Loopback-only |
| Security verification | Inspect host security capabilities | Capability report | `make host-check` | Host tools/devices | Read-only |
| Supply-chain SBOM | Generate SPDX and provenance attestation | SBOM artifact/attestation | Supply-chain Actions workflow | Syft action, GitHub OIDC | CI identity scoped |
| Guest hardware | Choose TPM, Secure Boot, encryption, screen, limits and more; see [the virtual machine](VIRTUAL-MACHINE.md) | Saved choices | GET/POST `/api/vms/NAME/features` | QEMU; some choices need swtpm, OVMF or hardware | Operator token; guest must be stopped |
| Live guest controls | `screen`, `input`, `set-memory`, `add-cpu`, `grow-disk`, `limit-disk`, `cable`, `interrupt`, `set-cpu`, `backup` | New state | POST `/api/vms/NAME/ACTION` | Running guest | Operator token; screen and input are not logged |
| Studio | Edit files, preview pages, run code in a guest copy, use a guest's screen, chat with a local model | Web page | GET `/studio` | Browser | Previews run in a sandbox without network access |
| AI engine | Start, stop, chat, compare processors; see [AI engine](AI-ENGINE.md) | Answer and speed | `/api/ai/engine`, `/api/ai/start`, `/stop`, `/chat`, `/benchmark` | llama.cpp, a GGUF model | Operator token; conversations are not logged |
| Firecracker | Start, pause, resume, snapshot, restore, stop | microVM state | `/api/firecracker` and `/api/firecracker/ACTION` | Firecracker, KVM | Operator token |
| Host devices | List, assign, release, slice, partition | Device state | `sudo aether host ...`; GET `/api/host/devices` | IOMMU, SR-IOV or MIG hardware | Changes need root on the host |
| Paired machines | Add, remove, list; run `remote_job`; see [several machines](SEVERAL-MACHINES.md) | Machine states | `aether node ...`; `/api/nodes`, `/add`, `/remove` | openssl | Mutual TLS 1.3 with pinned certificates |
| Trusted boot image | Sign a kernel and seal a root filesystem; see [trusted boot](TRUSTED-BOOT.md) | Boot disk, root disk, firmware settings | `scripts/build-trusted-image.py` | ukify, sbsign, veritysetup | You hold the signing key |
| Attestation | Challenge, quote, enrol, verify | Trusted or not | `aether attest ...` | TPM 2.0 | Quoting needs root |
| Kernel observation | Count system calls, fence a guest's network, measure wake-up delays | JSON | `sudo aether watch`, `fence`, `latency` | eBPF; timerlat tracer | Root on the host |
| Hardware test | Check this computer or phone, or verify a report | Signed or plain JSON report | `aether qualify run`; `aether qualify verify FILE` | Some checks need QEMU or root | Reads hardware; changes nothing |
| Self-healing guest | Guard, stop guarding, list | Healing history | POST `/api/vms/NAME/guard`, `/unguard`; GET `/api/guardian` | Running guest | Operator token |
| Find when it broke | Job `vm_when_broken`: guest and command | First failing checkpoint | POST `/api/jobs` | Checkpoints | Runs only in throwaway branches |
| Move a machine | Job `vm_teleport`: checkpoint and machine | Checkpoint on the other computer | POST `/api/jobs` | Same QEMU version | Receiver must opt in |
| Release signing | Create keys, sign, verify | Signed app and file list | `scripts/release-keys.sh`, `scripts/verify-release.sh` | Java, OpenSSH | Keys stay with you |
| Machine file | Plan, draft, apply | Guest and digest | POST `/api/machines/plan`, `/api/machines/draft`; job `machine_up` | Internet for downloads | A draft is never applied by itself |
| Images | List, download, import | Verified, immutable image | GET `/api/images`; jobs `image_fetch`, `image_import` | qemu-img | Hostile disks are refused |
| Policy | Set or remove | Digest in the ledger | POST `/api/vms/NAME/policy` | None | Fails closed |
| Ledger | Signed head, verify, prove, history, lineage | Proofs | GET `/api/ledger`, `/api/lineage`, `/api/vms/NAME/history`; POST `/api/ledger/verify` | OpenSSL | Append-only |
| Usage | Read | Processor time and energy per guest | GET `/api/usage` | Energy needs counters and root | Read-only |

Not available: signed operating system updates with rollback, native Microsoft desktop apps, CAD installation profiles, memory encryption (SEV-SNP, TDX) and a snapshot-replay digital twin.
