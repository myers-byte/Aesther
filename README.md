# AETHER-VM Ω³

Capability-aware VM and AetherOS engineering platform. The existing Python
control plane, SQLite allowlisted job queue, dashboard, QEMU launcher and
Buildroot target are preserved and extended with bounded NATS services,
multi-architecture QEMU launch, read-only heterogeneous CPU topology discovery,
RT kernel configuration, meta-observation, gaming VM preflight, and supply-chain workflows.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
make install && make verify
export AETHER_OPERATOR_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
make api
```

Open http://127.0.0.1:8787. In another terminal run `make host-check`,
`make vm-disk`, then `make vm-run`. The VM disk must contain a bootable OS. Optional NoCloud provisioning is documented in [Cloud-init guest provisioning](docs/CLOUD-INIT.md).

## Container services

```bash
cp .env.example .env
# Set GRAFANA_ADMIN_PASSWORD and AETHER_OPERATOR_TOKEN before starting Compose.
make compose-up
make compose-agents
make compose-workers
make compose-ai
make compose-observability
```

- Agent orchestrator: NATS JetStream, default-deny read-only tools; privileged
  requests are approval events only and are never executed.
- CPU worker: bounded SHA-256, integer-sum and ONNX inference tasks over JetStream. ONNX Runtime is pinned to CPUExecutionProvider; approved models are mounted read-only from `ai/models`.
- AI: optional Ollama CPU runtime with an authenticated dashboard prompt endpoint; download a model explicitly after start.
- Observability: Prometheus, Grafana, Loki, Tempo and OTLP Collector.

Services bind published ports to loopback. Do not expose NATS, Ollama or
dashboards publicly without a separate authenticated/TLS deployment design.

## Compose security hardening

Copy the example and set two independent 256-bit secrets. Generate each with
the Python command below; never reuse the same value and never commit .env.

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_hex(32))'
# Paste first value into NATS_TOKEN.
# Run again and paste the second value into AETHER_OPERATOR_TOKEN.
docker compose -f compose.yaml -f compose.hardening.yaml config --quiet
docker compose -f compose.yaml -f compose.hardening.yaml --profile agents --profile workers up -d --build
```

NATS authentication is passed through the Python NATS client's dedicated
token argument, not URL userinfo. The server retains its HTTP monitoring
listener for the existing healthcheck. The Control Center, agent orchestrator
and CPU worker all use the same NATS token. Redis was removed because no
service consumes it. Ollama has no native API authentication; its host port
is removed and it is attached to a dedicated Compose bridge shared only
with the Control Center; outbound access remains available for model downloads. The hardened Compose overlay refuses to start without both
NATS_TOKEN and AETHER_OPERATOR_TOKEN. Local .env files are git-ignored.

## VM, gaming and hardware

- `make vm-run`: x86_64 QEMU with KVM when accessible and TCG fallback.
- Containerized KVM is opt-in: set `KVM_GID=$(stat -c %g /dev/kvm)` and run Compose with `-f compose.yaml -f compose.kvm.yaml`; without the override the control center remains TCG-only. The KVM device is never exposed automatically.
- The control-center container has a dashboard HTTP healthcheck, PID limit and configurable CPU/memory ceilings (`AETHER_CONTROL_CPU_LIMIT`, `AETHER_CONTROL_MEMORY_LIMIT`).
- `make vm-multiarch`: QEMU system emulator selection for x86_64, aarch64 and
  riscv64. The guest disk must match the selected architecture.
- `make gaming`: safe host gaming preflight.
- `make gaming-vm`: launch an existing guest; VFIO requires explicit PCI IDs,
  complete IOMMU-group binding and operator host preparation.
- `make rt-bench`: run only on a booted PREEMPT_RT host with rt-tests installed.

TCG is a portable fallback, not a high-performance gaming accelerator.
GPU passthrough, PREEMPT_RT latency, TPM attestation and bare-metal performance
must be validated on matching hardware. No script automatically detaches host
GPU devices or changes kernel boot parameters.

## AetherOS

`make os` builds the compact Buildroot x86_64 development image. A separate
Debian/XFCE live-image workflow targets a graphical workstation; trigger it from
GitHub Actions → AetherOS desktop ISO. Neither should
be described as production-ready until image build, checksum and boot tests
have passed. The Linux 6.12.y PREEMPT_RT kernel fragment is configured in the
Buildroot defconfig; the final merged kernel config and booted RT behavior still
require validation.

## Android device runtime

The additive Android ARM64 companion app lives in [android/README.md](android/README.md).
It provides a local-only WebView/WebGL 2 control surface, JNI CPU feature detection,
thermal/memory-aware cooperative worker limits, a bounded native AETHER capsule
runner, a read-only KVM-access probe, and the AETHER Adaptive Realm Fabric (ARF)
for capability-gated backend negotiation and thermal-aware admission. GitHub Actions builds and tests an ARM64
debug APK and uploads it as a workflow artifact.

Android remains the trusted host kernel. This companion app is not a bootable
replacement OS or a Linux hypervisor. The separate ARM64 Buildroot guest target
can be built and TCG-boot-tested with `make os-arm64`; it is an ARM64 guest image,
not a device-flashable Android replacement and not yet launched by the APK.

## STOCHASTICA Ω v19 — temporal cognition and engineering suite

The default STOCHASTICA workspace is **v19**, integrated with the AETHER runtime.
The v19 engineering workspace retains the existing Fortuna/harvester, Acoustic
Mesh, temporal observatory and engineering panels while adding a native,
trainable temporal readout over the shared 32-state AETHER reservoir.

- **One feature-ingestion path:** browser/device feature batches are bounded and
  sent to the same-origin `/stochastica/features` endpoint. Clock, compute,
  microphone, motion, touch, camera and magnetometer observations are model
  inputs; browser sensor data is assigned **zero cryptographic entropy credit**.
- **Native temporal cognition:** a 32-state reservoir feeds a 33-parameter
  (bias plus 32 states) recursive-least-squares readout. It learns bounded
  next-interval timing targets, retains at most 4,096 samples, uses monotonic
  sample IDs to prevent replay, and persists weights/covariance with owner-only
  permissions. Status distinguishes `UNTRAINED`, `WARMING` and
  `TRAINED_UNQUALIFIED`; sample count is not an accuracy claim.
- **Local language interface:** optional natural-language chat uses only the
  explicitly configured local Ollama model. CPU threads, context, temperature,
  top-p and conversation history are bounded. An optional two-pass
  evidence/contradiction review is bounded; it is not an unending recursive
  process and does not expose tools, cloud inference or host actuation.
- **Fortuna security boundary:** Fortuna remains a single shared harness.
  Reseed credit comes from the operating-system CSPRNG only. Sensor/physical
  samples may be mixed with zero credit and cannot satisfy a cryptographic
  reseed threshold. No SP 800-90B, FIPS or physical-entropy certification is
  claimed by this software integration.

Local cognition routes are `GET /stochastica/cognition/status`,
`POST /stochastica/cognition/train` and
`POST /stochastica/cognition/chat`; they are loopback/approved local-profile
only. See [STOCHASTICA cognition architecture](docs/STOCHASTICA-COGNITION.md)
for data flow, controls, persistence and qualification boundaries.

The v19 software/browser tests do not replace real sensor, independent entropy,
physical harvesting, target-device performance or local-model quality
qualification.

## Evidence and registries

The Control Center **Integration audit** and `GET /api/coverage` distinguish
implemented, partial, hardware-gated and not-implemented features. The Control Center
also exposes kernel-reported CPU topology at `GET /api/topology`, cross-core ISA
evidence at `GET /api/cpu/features`, and authenticated simulation-only placement
proposals at `POST /api/placement/plan`; these endpoints do not change host affinity
or scheduler state.

- [Next-generation architecture](docs/AETHER-NEXT-GEN-ARCHITECTURE.md)
- [Adaptive Realm Fabric](docs/ADAPTIVE-REALM-FABRIC.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Unified hypervisor inventory contract](docs/HYPERVISOR-CONTRACT.md)
- [Integration matrix](docs/INTEGRATION-MATRIX.md)
- [Function catalogue](docs/FUNCTION-CATALOG.md)
- [Engine registry](docs/ENGINE-REGISTRY.md)
- [Real-time kernel](docs/REALTIME.md)
- [Gaming VM and VFIO](docs/GAMING-VM.md)
- [CPU-only inference contract](docs/AETHER-CPU-EXECUTION.md)
- [Meta-agent safety](docs/META-AGENT.md)
- [Multi-architecture](docs/MULTIARCH.md)
- [Security](docs/SECURITY.md)

## Remaining implementation boundaries

Not yet complete: Cloud Hypervisor/Firecracker, SR-IOV/MIG/vGPU hardware management, production LLM agent
planning and WASM tool sandboxing, transactional
production OSTree remote/signature and health-confirmed rollback policy, Secure Boot/UKI/dm-verity/LUKS provisioning, TPM quote
verification, production telemetry dashboards and log pipelines, native
Microsoft desktop applications, complete CAD/BIM/scientific workspace profiles,
multi-architecture AetherOS images, and QEMU snapshot-replay digital-twin
validation.

A green portable CI run validates repository software only. It does not prove
KVM availability, GPU operation, hard-real-time guarantees, physical desktop
boot or production deployment.

## VM lifecycle and AetherOS boot

The Control Center includes token-gated QEMU disk creation, start, pause, resume, stop, offline snapshots, direct AetherOS image boot and a read-only serial-console log view. `GET /api/hypervisors` provides a versioned, read-only inventory across QEMU VMFleet, external libvirt and KubeVirt while preserving each backend's lifecycle authority. KVM is selected only when accessible; otherwise QEMU uses TCG. A blank qcow2 guest disk is not a bootable operating system.

The Buildroot target installs a systemd control service and QEMU system/Linux-user targets for x86_64, AArch64, ARM and RISC-V64. The OS workflow builds the image and boots its kernel/rootfs under QEMU TCG, requiring the control service to announce its loopback API. On first Buildroot boot, the operator token is generated at /var/lib/aether/operator-token.

The API binds to loopback by default. For a deliberate non-loopback deployment, set AETHER_ALLOW_REMOTE_BIND=1, AETHER_OPERATOR_TOKEN, AETHER_TLS_CERT, AETHER_TLS_KEY and an exact AETHER_ALLOWED_HOSTS list. Remote API and metrics reads as well as writes require the Bearer token; remote sockets use TLS 1.2 or newer. Keep the private key outside the repository. The supplied Compose profile uses the separate AETHER_LOOPBACK_PUBLISHED_CONTAINER=1 exception only because Docker publishes the API as 127.0.0.1:8787 on the host; the API still requires the bearer token for every /api/* and /metrics read/write and checks AETHER_ALLOWED_HOSTS. Do not enable this exception if changing the host port mapping to 0.0.0.0 or a public interface.

### Local AI activation

Set AETHER_OLLAMA_MODEL in .env, run make compose-ai, then run docker compose exec ollama ollama pull qwen2.5:1.5b. The Control Center AI Runtime panel then checks the local model and sends authenticated, bounded prompts to Ollama. No cloud model endpoint is used by this integration.

## JetStream agent and worker execution

Start the optional task planes with `make compose-agents` and `make compose-workers`. Both workers use explicit acknowledgements, heartbeat extensions, bounded exponential retries and persisted dead-letter streams with a configurable delivery ceiling. The Agent Bus publishes bounded JSON tasks to NATS JetStream. Agent tools are read-only; CPU tasks include bounded SHA-256/integer sums and ONNX inference. ONNX inference is CPU-only (`CPUExecutionProvider`), uses models from the offline `ai/models` cache mounted read-only, and does not require CUDA, ROCm, Vulkan or a GPU worker. The legacy `/api/bus/gpu` route is retained temporarily as a deprecated alias to the CPU lane; it cannot dispatch GPU work. The API does not expose shell execution. The dedicated JetStream integration workflow exercises a real CPU-worker round trip.

### CPU inference runtime

The inference worker uses the standard ONNX Runtime CPU package and explicitly constructs sessions with `providers=["CPUExecutionProvider"]`. It runs as an unprivileged container, reads approved ONNX models from `ai/models` through a read-only mount, and applies bounded input/output tensor sizes and CPU thread limits. It never probes or selects a GPU provider. The QEMU VM accelerator setting (KVM or TCG) is independent of this model-execution policy.

The dashboard VM controller uses QMP for pause, resume and graceful guest powerdown/quit, with verified process identity and a bounded signal fallback. It also exposes the serial log, verified snapshot inventory and confirmation-gated restore with a pre-restore disk backup.


## Kubernetes-native deployment

A separate self-hosted Kubernetes plane is available for K3s. The repository includes a checksum-pinned K3s bootstrap for x86_64 and ARM64, plus manifests and deployment tooling for the existing Control Center, persistent NATS JetStream, CPU worker and agent orchestrator. It uses K3s/containerd at runtime; Buildah or Docker is only a local image builder, not the container runtime. NATS traffic and the Control Center use per-deployment CA-validated TLS. KubeVirt adds an optional x86_64 hardware-accelerated guest VM plane. See [Kubernetes deployment](docs/KUBERNETES.md). It is intentionally internal-only by default and does not enable public Ingress or grant pods KVM/GPU access.

## KubeVirt guest virtualization

A pinned KubeVirt v1.10.0 + CDI v1.67.0 deployment adds Kubernetes-native AetherOS VMs on self-hosted K3s hosts with hardware KVM. Install with `make kubevirt-install`, install the verified `virtctl` client with `make virtctl-install`, build the Debian Live desktop with `make desktop-image`, then provision with `make kubevirt-guest`. The Control Center includes authenticated KubeVirt guest status, start/stop and conditional live-migration controls. See [KubeVirt operations](docs/KUBEVIRT.md) for hardware gates, persistence, security boundaries, graphical console and production acceptance evidence.
