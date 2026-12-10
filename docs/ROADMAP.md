# Roadmap and implementation gates

## Integrated in the current branch
- QEMU x86_64 launcher with KVM auto-selection and TCG fallback, QMP lifecycle commands and a portable TCG process smoke.
- Buildroot starting configurations for x86_64, AArch64 and RISC-V 64; only x86_64 is in the default image build workflow.
- PREEMPT_RT kernel config fragments and read-only boot-argument guidance.
- VFIO/IOMMU/GPU preflight without automatic host device detachment.
- Local allowlisted SQLite job queue and a read-only worker for host snapshot, VM preflight and capacity estimate tasks.
- Host/job web dashboard; Prometheus/Grafana/Loki/Tempo Compose profile.
- AI backend preflight and optional Ollama CPU container.
- Browser isolated-profile launcher, XFCE guest install profile, base SDK and open engineering package install profiles.
- Microsoft 365 web-app shortcut generator using user-installed Edge/Chromium.
- Offline qcow2 backup/restore scripts, QMP snapshot helper and digital-twin snapshot entry point.
- Structural 21-plane requirement inventory, function catalog, engine registry and platform limitations.
- GitHub portable, agent, AI, OS, SBOM, benchmark, self-hosted GPU and self-hosted KVM workflows.

## Mandatory remaining gates
1. Finish the current Buildroot x86_64 build, boot the generated image under QEMU, and validate serial login and systemd services.
2. Validate AArch64 and RISC-V builds independently; do not treat defconfigs as tested support.
3. Build and integrate the full desktop, app center, browser/PWA policies, remote VM console and UI-driven VM lifecycle.
4. Complete QEMU virtio-fs, cloud-init, libvirt/Cloud Hypervisor/Firecracker options, isolated networking, cgroups, CPU/NUMA pinning and recovery.
5. Integrate GPU worker runtime and VFIO guest assignment on supported hardware; test CUDA/ROCm/Vulkan separately.
6. Deliver Gamescope/Proton/Wine/Steam/GameMode/MangoHud/PipeWire gaming session and performance validation.
7. Implement actual AI inference, signed model registry, offline model cache, GPU backends and model benchmarks.
8. Complete NATS-backed worker scheduling, retries/dead letters, cgroups/cpuset/NUMA and safe real-time task admission.
9. Implement agent sandboxing, MCP adapters, policy evaluation, human approval, capability tokens and append-only audit.
10. Complete OSTree/RAUC immutable updates, UKI, Secure Boot, TPM attestation, dm-verity, LUKS, SELinux/AppArmor enforcement and tested rollback.
11. Complete eBPF/OTel exporters, Prometheus metrics, dashboards, alerting, traces and GPU/AI/VM/worker instrumentation.
12. Implement formal policy verification, signed canary deployment, deterministic digital-twin replay and self-healing rollback.
13. Add SLSA provenance, Sigstore signing, pinned dependencies and reproducible image builds.
14. Complete Microsoft SDK integration (PowerShell/.NET/Azure CLI), app compatibility testing, BIM/IFC tooling and scientific/engineering project validation.
15. Add authenticated/authorized API, CSRF protection, audit storage and secure remote access.

A feature is complete only when executable code, tests and relevant target evidence exist. A successful GitHub-hosted TCG run cannot prove KVM, GPU, VFIO, hard real-time, TPM, Secure Boot or physical rollback.
