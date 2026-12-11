# AetherOS integration acceptance matrix

The authoritative machine-readable matrix is exposed at `GET /api/coverage` and shown in the Control Center under **Integration audit**.

## Status definitions

- **implemented** — repository code and automated tests exist for the described scope.
- **partial** — only a bounded part exists; the evidence field explains the boundary.
- **hardware_gated** — safe preflight exists, but operation depends on host hardware and isolation checks.
- **not_implemented** — listed as a requirement or design option only; do not treat it as installed.

## Build targets

- **Buildroot**: compact x86_64 development/appliance image with an optional Linux 6.12.y PREEMPT_RT kernel fragment.
- **Debian live**: intended XFCE graphical workstation image, built separately by `.github/workflows/desktop-image.yml`.
- The Debian ISO is not accepted until the workflow succeeds, the ISO checksum is verified, and a boot test is recorded.
- A successful Python CI run validates the control plane only. It does not prove VM acceleration, real-time scheduling, GPU passthrough, secure boot, TPM attestation or physical desktop boot.

## Local service profiles

- `make compose-up`: local control center, loopback port 8787.
- `make compose-ai`: optional Ollama CPU runtime on loopback port 11434.
- `make compose-agents`: restricted NATS JetStream agent orchestrator with read-only allowlisted tools, explicit acknowledgements, bounded retries and persisted dead letters.
- `make compose-workers`: NATS JetStream, Redis and bounded CPU worker for SHA-256/integer-sum tasks. Agent/CPU/GPU JetStream consumers use explicit acknowledgements, bounded exponential retries, heartbeat renewal for long-running tasks and persisted dead-letter streams; SQLite operator jobs separately use expiring leases, stale-worker fencing and bounded retries.
- `make compose-gpu-workers`: optional ONNX Runtime JetStream worker with provider detection, CPU fallback, heartbeat renewal, bounded retries and persisted dead letters; the base image includes CPU inference only.
- `make compose-observability`: Prometheus, Grafana, Loki, Tempo and OpenTelemetry Collector. Grafana requires `GRAFANA_ADMIN_PASSWORD` in `.env`.
- `make meta-once`: one evidence-first meta-agent cycle; `make meta` runs the observer continuously.
- `make gaming-vm`: starts an existing gaming guest; passthrough requires explicit pre-bound VFIO PCI IDs and usable KVM.
- `make compose-down`: stop Compose services without deleting named data volumes.

## Acceptance gates

1. CI tests, shell syntax, Compose configuration and container image build pass on the current PR head.
2. Buildroot workflow uploads non-empty kernel and root filesystem artifacts.
3. Desktop workflow uploads the ISO and SHA-256 file.
4. ISO is boot-tested in QEMU/TCG and then on supported bare-metal hardware.
5. UI/API checks cover health, host telemetry, architecture, coverage and allowlisted job queue.
6. Privileged host execution remains disabled until capability-scoped authorization and explicit per-action approval are implemented. Operator authentication, same-origin checks, bounded request bodies and audit events are in place; remote binds additionally require TLS 1.2+ and authenticate read endpoints.
7. KVM, VFIO, PREEMPT_RT, TPM and GPU tests run only on matching self-hosted hardware. GitHub-hosted TCG CI is the portable fallback.
8. The meta-agent is observe-only. The digital-twin stage is a conservative policy gate, not a physical-system simulator; no tuning is applied automatically.
9. The RT kernel fragment must survive Kconfig merge and be verified in the built kernel configuration before RT capability is claimed.

## Current engineering boundary

The architecture and optional technology registries are planning metadata. A package name, plane, UI card or workflow definition is not proof that a daemon is installed, configured, started or healthy. Use the evidence returned by `/api/coverage` and the corresponding CI artifacts to determine status.


Compose worker profiles use Docker cgroup-backed CPU, memory and PID ceilings and wait for NATS health before connecting. Override the limits with the `AETHER_*_CPU_LIMIT` and `AETHER_*_MEMORY_LIMIT` variables in `.env`; `AETHER_MAX_DELIVERIES` is clamped to 1–10 (default 5). These are quota/ceiling controls, not CPU affinity or NUMA pinning.


JetStream worker delivery is at-least-once, not exactly-once. Results and dead-letter records are persisted before source acknowledgement; downstream consumers must deduplicate by task ID where duplicate effects matter. Dead-letter streams are bounded by message count, total bytes and age.
