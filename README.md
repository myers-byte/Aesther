# AETHER-VM Ω³

Capability-aware VM and AetherOS engineering platform. The existing Python
control plane, SQLite allowlisted job queue, dashboard, QEMU launcher and
Buildroot target are preserved and extended with bounded NATS services,
multi-architecture QEMU launch, RT kernel configuration, meta-observation,
gaming VM preflight, and supply-chain workflows.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
make install && make verify
export AETHER_OPERATOR_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
make api
```

Open http://127.0.0.1:8787. In another terminal run `make host-check`,
`make vm-disk`, then `make vm-run`. The VM disk must contain a bootable OS.

## Container services

```bash
cp .env.example .env
# Set GRAFANA_ADMIN_PASSWORD and AETHER_OPERATOR_TOKEN before starting Compose.
make compose-up
make compose-agents
make compose-workers
make compose-gpu-workers
make compose-ai
make compose-observability
```

- Agent orchestrator: NATS JetStream, default-deny read-only tools; privileged
  requests are approval events only and are never executed.
- CPU worker: bounded SHA-256 and integer-sum tasks over JetStream.
- AI: optional Ollama CPU runtime with an authenticated dashboard prompt endpoint; download a model explicitly after start.
- Observability: Prometheus, Grafana, Loki, Tempo and OTLP Collector.

Services bind published ports to loopback. Do not expose NATS, Redis, Ollama or
dashboards publicly without a separate authenticated/TLS deployment design.

## Compose security hardening

For the authenticated Compose task plane, create a private, untracked .env
file and set a 256-bit NATS token:

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_hex(32))'
# Paste the generated value into NATS_TOKEN in .env.
# Run the command again; paste its new value into AETHER_OPERATOR_TOKEN.
docker compose -f compose.yaml -f compose.hardening.yaml config --quiet
docker compose -f compose.yaml -f compose.hardening.yaml --profile agents --profile workers up -d --build
```

The hardening overlay configures NATS token authentication and passes the token
through the Python NATS client's dedicated token argument (not URL userinfo).
It covers the Control Center, agent orchestrator, CPU worker and GPU worker.
Redis was removed from Compose because no repository service consumes it.

Ollama does not provide native API authentication in this deployment. Its
published host port is disabled and its API is isolated on an internal Compose
network shared only with the Control Center. Do not attach untrusted containers
to that network. The Control Center requires a non-empty AETHER_OPERATOR_TOKEN
for operator actions. Never commit the local .env file.

## Kubernetes-native deployment

A separate self-hosted Kubernetes plane is available for K3s. The repository
includes a checksum-pinned K3s bootstrap for x86_64 and ARM64, plus manifests
and deployment tooling for the existing Control Center, persistent NATS
JetStream, CPU worker and agent orchestrator. It uses K3s/containerd at runtime;
Buildah or Docker is only a local image builder, not the container runtime. NATS traffic and the Control Center use per-deployment CA-validated TLS.
KubeVirt adds an optional x86_64 hardware-accelerated guest VM plane.
See [Kubernetes deployment](docs/KUBERNETES.md). It is intentionally internal-
only by default and does not enable public Ingress or grant pods KVM/GPU access.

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

## Evidence and registries

The Control Center **Integration audit** and `GET /api/coverage` distinguish
implemented, partial, hardware-gated and not-implemented features.

- [Architecture](docs/ARCHITECTURE.md)
- [Integration matrix](docs/INTEGRATION-MATRIX.md)
- [Function catalogue](docs/FUNCTION-CATALOG.md)
- [Engine registry](docs/ENGINE-REGISTRY.md)
- [Real-time kernel](docs/REALTIME.md)
- [Gaming VM and VFIO](docs/GAMING-VM.md)
- [Meta-agent safety](docs/META-AGENT.md)
- [Multi-architecture](docs/MULTIARCH.md)
- [Security](docs/SECURITY.md)

## Remaining implementation boundaries

Not yet complete: vendor GPU runtime/device integration for CUDA/ROCm/Vulkan/OpenVINO providers, Cloud Hypervisor/Firecracker, SR-IOV/MIG/vGPU, production LLM agent
planning and WASM tool sandboxing, retry/dead-letter worker queues, transactional
OSTree/RAUC updates, Secure Boot/UKI/dm-verity/LUKS provisioning, TPM quote
verification, production telemetry dashboards and log pipelines, native
Microsoft desktop applications, complete CAD/BIM/scientific workspace profiles,
multi-architecture AetherOS images, and QEMU snapshot-replay digital-twin
validation.

A green portable CI run validates repository software only. It does not prove
KVM availability, GPU operation, hard-real-time guarantees, physical desktop
boot or production deployment.

## VM lifecycle and AetherOS boot

The Control Center includes token-gated QEMU disk creation, start, pause, resume, stop, offline snapshots, direct AetherOS image boot and a read-only serial-console log view. KVM is selected only when accessible; otherwise QEMU uses TCG. A blank qcow2 guest disk is not a bootable operating system.

The Buildroot target installs a systemd control service and QEMU system/Linux-user targets for x86_64, AArch64, ARM and RISC-V64. The OS workflow builds the image and boots its kernel/rootfs under QEMU TCG, requiring the control service to announce its loopback API. On first Buildroot boot, the operator token is generated at /var/lib/aether/operator-token.

The API binds to loopback by default. For a deliberate non-loopback deployment, set AETHER_ALLOW_REMOTE_BIND=1, AETHER_OPERATOR_TOKEN, AETHER_TLS_CERT, AETHER_TLS_KEY and an exact AETHER_ALLOWED_HOSTS list. Remote API and metrics reads as well as writes require the Bearer token; remote sockets use TLS 1.2 or newer. Keep the private key outside the repository. The supplied Compose profile uses the separate AETHER_LOOPBACK_PUBLISHED_CONTAINER=1 exception only because Docker publishes the API as 127.0.0.1:8787 on the host; the API still requires the bearer token for every /api/* and /metrics read/write and checks AETHER_ALLOWED_HOSTS. Do not enable this exception if changing the host port mapping to 0.0.0.0 or a public interface.

### Local AI activation

Set AETHER_OLLAMA_MODEL in .env, run make compose-ai, then run docker compose exec ollama ollama pull qwen2.5:1.5b. The Control Center AI Runtime panel then checks the local model and sends authenticated, bounded prompts to Ollama. No cloud model endpoint is used by this integration.

## JetStream agent and worker execution

Start the optional task planes with make compose-agents, make compose-workers or make compose-gpu-workers. The Agent Bus panel publishes bounded JSON tasks to NATS JetStream and displays recent persisted results. Agent tools are read-only; CPU tasks are bounded SHA-256/integer-sum operations; GPU tasks are provider probes or ONNX inference from the offline ai/models cache. The API does not expose shell execution. The dedicated JetStream integration workflow exercises a real CPU-worker round trip.

### NVIDIA GPU worker

The default GPU worker image uses ONNX Runtime CPU fallback. On a Linux host with a compatible NVIDIA driver and NVIDIA Container Toolkit, use make compose-gpu-nvidia to build and run the CUDA/cuDNN ONNX Runtime image with explicit GPU device reservation. Pull or place approved ONNX models under ai/models. This path is hardware-gated; the repository does not claim a GPU execution pass until a real GPU runner reports CUDAExecutionProvider and completes an inference test.

The dashboard VM controller uses QMP for pause, resume and graceful guest powerdown/quit, with verified process identity and a bounded signal fallback. It also exposes the serial log, verified snapshot inventory and confirmation-gated restore with a pre-restore disk backup.


## KubeVirt guest virtualization

A pinned KubeVirt v1.10.0 + CDI v1.67.0 deployment adds Kubernetes-native AetherOS VMs on self-hosted K3s hosts with hardware KVM. Install with `make kubevirt-install`, install the verified `virtctl` client with `make virtctl-install`, build the Debian Live desktop with `make desktop-image`, then provision with `make kubevirt-guest`. The Control Center includes authenticated KubeVirt guest status, start/stop and conditional live-migration controls. See [KubeVirt operations](docs/KUBEVIRT.md) for hardware gates, persistence, security boundaries, graphical console and production acceptance evidence.
