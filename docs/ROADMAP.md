# AETHER-VM Ω³ engineering roadmap

This roadmap distinguishes code integration from hardware qualification. A subsystem is complete only when its implementation, tests, operator interface and failure behavior are committed.

## Foundation
1. API authentication and role-based authorization before any remote bind.
2. QMP-based VM supervision, process ownership, graceful guest shutdown and crash recovery.
3. Guest image provisioning, cloud-init, network isolation, serial/VNC console and lifecycle tests.
4. Buildroot image boot test in CI using QEMU TCG.
5. Package and service integration for a usable minimal AetherOS guest.

## Platform planes
6. PREEMPT_RT kernel source/patch integration and cyclictest acceptance on target hardware.
7. AI CPU runtime, offline model cache, signed model metadata and resource budgets.
8. Sandboxed agent tool execution, approvals and append-only audit.
9. CPU/GPU worker scheduling with cgroups v2 and hardware-aware capability discovery.
10. Gaming stack with Mesa/Vulkan/Gamescope/Proton and verified GPU path.
11. Observability with OpenTelemetry, Prometheus, Grafana, Loki and eBPF probes.
12. Transactional OS updates, signed images, SBOM, provenance and rollback.
13. ARM64 and RISC-V builds with architecture-specific boot tests.
14. Cloud Hypervisor and Firecracker backends with separate compatibility suites.
15. VFIO/IOMMU GPU passthrough and SR-IOV only on supported hardware.

## Acceptance gates
- Unit and integration tests on every commit.
- Buildroot image creation and QEMU TCG boot in CI.
- KVM and GPU tests on appropriately labelled self-hosted runners.
- Security review before remote management.
- No performance or real-time claims without reproducible measurements.
