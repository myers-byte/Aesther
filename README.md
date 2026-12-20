# AestherOS | AETHER-VM Ω³

**AestherOS** is an open engineering platform for Linux virtualisation, a capability-aware operating-system environment, local compute services and an operator Control Center. **AETHER-VM Ω³** is its virtual-machine and host-orchestration layer. The repository combines a Python control plane, QEMU-based virtualisation, Buildroot and Debian Live OS build paths, Kubernetes/KubeVirt deployment options, a native Android companion, and the STOCHASTICA Ω v19 temporal-cognition workspace.

> **Project status:** this is an actively developed engineering platform. Feature availability is evidence-based: a component may be implemented in code, optional, partial, hardware-gated or planned. A dashboard entry or successful source-code CI run is not proof that a host has the required package, device, firmware or production qualification. See the [operations manual](docs/OPERATIONS-MANUAL.md) and [integration matrix](docs/INTEGRATION-MATRIX.md).

## What is included

| Area | Included capability | Current boundary |
|---|---|---|
| Operator Control Center | Python HTTP API, browser dashboard, SQLite job/audit records, token-gated operations | Local control plane; privileged arbitrary shell execution is not exposed |
| VMFleet | QEMU/QCOW2 lifecycle, QMP controls, snapshots, guest logs, admission checks | KVM when available; TCG fallback; guest disk must contain a bootable OS |
| AetherOS images | Buildroot x86_64 appliance/development image; separate Debian/XFCE Live desktop ISO workflow | Build and boot acceptance are separate; desktop ISO must be built and boot-tested |
| Multi-architecture | QEMU system-emulator selection for x86_64, AArch64 and RISC-V64 | Emulator support does not mean a native AetherOS image exists for every architecture |
| Host intelligence | Read-only CPU topology, NUMA/cache/capability observations and explainable placement proposals | Placement is simulation-only; no automatic affinity or scheduler changes |
| Adaptive Realm Fabric | Capability-first backend discovery and admission policy | Candidate discovery does not imply installation or lifecycle support for every backend |
| Cloud-native plane | Self-hosted K3s deployment with containerd, NATS JetStream and optional KubeVirt | Single-node reference deployment is not HA; KubeVirt requires compatible KVM hardware |
| Local AI and workers | Optional Ollama CPU inference, bounded CPU tasks and ONNX Runtime CPUExecutionProvider | No GPU inference worker is provided |
| Agent services | NATS JetStream task orchestration with allowlisted read-only tools, bounded retries and dead-letter handling | Privileged actions are approval/audit events, not an execution path |
| STOCHASTICA Ω v19 | Shared 32-state temporal reservoir, 33-parameter RLS readout, local-model chat integration, engineering/harvester workspace | Browser sensor observations have zero cryptographic entropy credit; no entropy/FIPS certification is claimed |
| Android companion | ARM64 app, JNI capability probe, WebView/WebGL 2 dashboard and bounded native capsule | Not a replacement Android OS, kernel, hypervisor or currently packaged Linux guest |
| Observability | Prometheus, Grafana, Loki, Tempo and OpenTelemetry Collector Compose profile | Optional local stack; configure credentials before starting |

## Quick start — Linux host

The primary development path uses Python, QEMU and Make. Run commands from the repository root.

### 1. Install the Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade pip
make install
make verify
```

### 2. Start the Control Center

```bash
export AETHER_OPERATOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
make api
```

Open **http://127.0.0.1:8787** in a browser. Keep the token in the environment of the API process; do not commit it or paste it into public issue reports. The API binds to loopback by default.

### 3. Inspect the host and launch a VM

```bash
make host-check
make vm-disk       # creates a blank 16 GiB QCOW2 disk
# Install a guest OS into the disk before attempting to boot it.
make vm-run
```

QEMU uses KVM when the host exposes accessible `/dev/kvm`; otherwise it can use TCG software emulation. TCG is useful for portability and CI smoke tests, not high-performance desktop or gaming use. See [VM operations](docs/OPERATIONS-MANUAL.md#virtual-machine-operations).

## Container services

The optional Compose profiles provide the Control Center, JetStream agents/workers, local Ollama inference and observability. Generate independent secrets first:

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_hex(32))'
# Set AETHER_OPERATOR_TOKEN to a fresh value.
python3 -c 'import secrets; print(secrets.token_hex(32))'
# Set NATS_TOKEN to a different fresh value.
# Set GRAFANA_ADMIN_PASSWORD to a strong, unique password.
make compose-config
make compose-up
```

Start only the planes required:

```bash
make compose-agents
make compose-workers
make compose-ai
make compose-observability
```

The services publish host ports on loopback. Do not expose NATS, Ollama, Grafana, Prometheus, Loki, Tempo or the Control Center directly to the public internet. For shutdown, run `make compose-down`; named data volumes are retained.

## Build AetherOS

| Target | Command | Result |
|---|---|---|
| Buildroot x86_64 | `make os` | Buildroot kernel/rootfs image, followed by QEMU TCG boot acceptance |
| Buildroot AArch64 guest | `make os-arm64` | ARM64 guest image and QEMU boot acceptance |
| Debian/XFCE desktop ISO | `make desktop-image` | Local desktop Live ISO build; requires the documented Debian build dependencies and sudo |
| Desktop ISO CI | GitHub Actions → **AetherOS desktop ISO** | CI-built ISO and checksum artifacts when that workflow succeeds |

The Buildroot image is the compact development/appliance target. The Debian Live image is a separate graphical workstation target. Neither should be called production-ready solely because it builds. Follow the image checksum, boot, persistence and hardware acceptance procedures in the [operations manual](docs/OPERATIONS-MANUAL.md#aetheros-image-and-desktop-operations).

## Virtualisation and deployment options

- **QEMU/KVM:** primary local VM execution backend; TCG fallback for supported emulation targets.
- **Snapshots and provisioning:** QCOW2 snapshot/list/restore commands and optional NoCloud cloud-init seed attachment.
- **Gaming VM:** preflight and launch an existing guest; VFIO GPU/device assignment requires operator-prepared IOMMU groups and explicit PCI IDs.
- **Cloud Hypervisor:** optional, separately configured single-instance lifecycle adapter with kernel/rootfs and KVM prerequisites; networking, snapshots and migration are not provided by this adapter.
- **libvirt:** read-only external inventory; AETHER does not adopt or control externally owned domains.
- **Firecracker:** standalone preflight/launcher direction; not a VMFleet-managed lifecycle backend.
- **K3s/Kubernetes:** self-hosted containerd deployment for the Control Center, JetStream and workers.
- **KubeVirt:** optional Kubernetes-managed AetherOS desktop guest; requires compatible x86_64 KVM nodes, CDI/storage and operator-side VNC/console tooling.

These backends retain independent lifecycle authority. A unified inventory is observational; it does not mean guests can be transparently migrated or managed across backends.

## STOCHASTICA Ω v19

STOCHASTICA is an integrated but distinct engineering and temporal-cognition workspace. Its native readout uses a shared 32-state reservoir and a 33-parameter (bias plus 32 states) recursive-least-squares model. The bounded sample window, monotonic sample identifiers, persisted model state and training maturity indicators are described in [STOCHASTICA cognition architecture](docs/STOCHASTICA-COGNITION.md).

The optional natural-language interface calls an explicitly configured local Ollama model. It does not provide cloud inference, arbitrary tool execution or host actuation. Browser/device sensor observations are model inputs only and receive **zero cryptographic entropy credit**. Fortuna reseed credit remains exclusively OS-CSPRNG-authoritative. No SP 800-90B, FIPS or physical-entropy certification is claimed.

## Android ARM64 companion

The Android app is documented in [android/README.md](android/README.md). It uses Android's existing host kernel and provides a local WebView control surface, WebGL 2 renderer reporting, JNI CPU-feature detection and bounded in-process native capsule execution. It does not replace Android, flash firmware, change governors or pin cores. QEMU/OCI/WASM backends are not bundled in the current APK.

## Technology and architecture map

- [Full operator and administrator manual](docs/OPERATIONS-MANUAL.md)
- [System architecture](docs/ARCHITECTURE.md)
- [Next-generation architecture and CPU strategy](docs/AETHER-NEXT-GEN-ARCHITECTURE.md)
- [Adaptive Realm Fabric](docs/ADAPTIVE-REALM-FABRIC.md)
- [Hypervisor inventory contract](docs/HYPERVISOR-CONTRACT.md)
- [Integration and acceptance matrix](docs/INTEGRATION-MATRIX.md)
- [Function catalogue](docs/FUNCTION-CATALOG.md)
- [Engine registry and implementation status](docs/ENGINE-REGISTRY.md)
- [Real-time kernel engineering](docs/REALTIME.md)
- [Gaming VM and VFIO](docs/GAMING-VM.md)
- [Multi-architecture VM targets](docs/MULTIARCH.md)
- [Security model](docs/SECURITY.md)
- [Kubernetes deployment](docs/KUBERNETES.md)
- [KubeVirt operations](docs/KUBEVIRT.md)
- [Cloud-init guest provisioning](docs/CLOUD-INIT.md)
- [STOCHASTICA cognition](docs/STOCHASTICA-COGNITION.md)
- [Android companion](android/README.md)

## Important engineering boundaries

The repository contains advanced technology interfaces and roadmap documentation, but the following must not be mistaken for completed production capabilities:

- Yocto is a product-distro candidate; the current documented OS build target is Buildroot plus a separate Debian Live workflow.
- PREEMPT_RT configuration and latency testing require a compatible booted kernel and target-hardware measurements; hard real-time guarantees are not implied.
- Secure Boot, UKI, TPM quote verification, dm-verity, LUKS provisioning, signed OSTree remotes and health-confirmed production rollback require independent configuration and acceptance.
- SELinux/AppArmor, eBPF, seccomp/Landlock, IOMMU/VFIO, CUDA/ROCm/Vulkan compute, GPU passthrough, SR-IOV, MIG, vGPU, confidential-computing features and hardware accelerators are capability- and platform-dependent; a registry entry is not proof of support.
- Cloud Hypervisor's current adapter is limited; Firecracker is not managed by VMFleet.
- GPU inference is not provided; ONNX inference is explicitly CPUExecutionProvider-only.
- QEMU multi-architecture execution does not mean AetherOS images are available for every architecture.
- K3s single-node deployment is not highly available. KubeVirt live migration requires multiple eligible KVM nodes and shared RWX storage and is disabled by default.
- Android companion execution is not an Android replacement OS or a packaged Linux VM.
- STOCHASTICA sensor mixing is not an entropy certification or cryptographic source.

Use `GET /api/coverage`, the Control Center **Integration audit**, CI artifacts and target-host acceptance evidence to determine the actual state of each capability. The project makes no performance, security-certification or production-readiness claim without reproducible evidence for the exact build and target environment.

## Contributing

Contributions should include focused tests, reproducible commands, updated documentation and an explicit statement of hardware or deployment prerequisites. Preserve fail-closed security boundaries and distinguish implemented behavior from plans. Never commit credentials, private keys, personal data, guest disks or generated secrets. See the repository's contribution and security guidance before opening a pull request.
