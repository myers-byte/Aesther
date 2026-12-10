# Roadmap

## Delivered in integration/aether-vm-omega3-platform
- QEMU KVM/TCG selection, portable TCG CI smoke and QMP lifecycle controls with stale/active socket protection.
- Buildroot x86_64 systemd/PREEMPT_RT configuration work.
- GPU/VFIO read-only preflight, gaming/AI/worker/agent launch checks.
- Read-only meta observation, eBPF example, benchmark and SBOM workflows.
- Architecture, security, acceptance and runbook documentation.

## Remaining implementation gates
1. Run and verify the complete Buildroot image build and boot it under QEMU.
2. Implement authenticated API, authorization, audit trail and a durable VM lifecycle state machine.
3. Complete desktop/UI session, browser/app launcher and remote console.
4. Add virtio-fs, cloud-init, network isolation, cgroups and recovery/backup automation.
5. Measure PREEMPT_RT latency on the target bare-metal hardware; do not claim hard real-time without evidence.
6. Implement real local inference services, signed model registry, sandboxed agent execution and human approval gates.
7. Complete Prometheus/OpenTelemetry, signed updates, TPM/Secure Boot/dm-verity/LUKS verification.
8. Add validated ARM64 and RISC-V builds, digital-twin snapshot replay and GPU runtime-specific CI.
