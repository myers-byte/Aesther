# AETHER-VM Ω³

Capability-aware VM and AetherOS engineering platform. Preserves the initial Python control plane, SQLite allowlisted job queue, dashboard, QEMU launcher and Buildroot image target while expanding host capability reporting, QEMU auto-acceleration and the engineering documentation.

## Quick start
```bash
python3 -m venv .venv && source .venv/bin/activate
make install && make verify
make api
```
Open http://127.0.0.1:8787. In another terminal: `make host-check`, `make vm-disk`, `make vm-run`.

## Containerized services

```bash
cp .env.example .env
# Set GRAFANA_ADMIN_PASSWORD in .env before enabling observability.
make compose-up
# Optional profiles:
make compose-ai
make compose-workers
make compose-observability
```
The API is published on loopback only. NATS and Redis provide infrastructure profiles; task consumers are not yet implemented. Ollama is an optional local CPU runtime; pull a model explicitly after starting it, for example `docker compose exec ollama ollama pull qwen2.5:0.5b`. Do not expose these ports publicly.

## Integration evidence
The Control Center's **Integration audit** section and `GET /api/coverage` report what is implemented, partial, hardware-gated or not implemented. Treat the registry as a roadmap, not as evidence that all listed technologies are installed.

## Acceleration
QEMU uses KVM only when /dev/kvm is accessible; otherwise it selects TCG. Set AETHER_ACCEL=kvm to require KVM. TCG is portable but slower. VFIO requires host IOMMU configuration and explicit device assignment; gaming command is preflight only.

## AetherOS
`make os` builds the Buildroot x86_64 development image. It is not yet a production desktop OS. Read [architecture](docs/ARCHITECTURE.md), [real-time](docs/REALTIME.md), [GPU](docs/GPU.md), [security](docs/SECURITY.md).

## Implementation status
Implemented: loopback dashboard/API, SQLite allowlisted job metadata, host capability detection, QEMU TCG/KVM selection, Buildroot bootstrap, CI tests, host verification and safe gaming/meta preflight.
Partial: minimal Buildroot kernel/rootfs, observability and AI compose profiles, twenty-plane dashboard catalogue.
Not implemented/validated: guest desktop, Microsoft app integration, functional AI/agent workers, GPU passthrough execution, SR-IOV/MIG, PREEMPT_RT latency, Secure Boot/TPM attestation, dm-verity/LUKS/OSTree, rollback orchestration, production auth, remote console and multi-arch boot images.
A green GitHub CI run does not prove KVM, GPU or hard-real-time capability.
