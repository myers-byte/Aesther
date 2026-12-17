# AETHER-VM Ω³ implementation status

This file reports repository evidence, not a declaration that every technology is production-ready.

## Integrated in the repository

- 21-plane architecture catalogue and separate 22-technology registry.
- Host capability detection, CPU/memory telemetry and cgroup-v2 resource budgets (advisory only).
- Operator-authenticated API writes with constant-time Bearer token comparison, Host allowlist, Origin validation and SQLite audit events.
- SQLite queue and bounded read-only workers for host, capacity, VM and gaming preflight.
- QEMU x86_64 VM API: qcow2 disk creation, start, pause, resume, stop, preflight and offline snapshot.
- Optional NoCloud provisioning builds bounded seed images and attaches them read-only to default/AetherOS launch paths; guest datasource and `cloud-localds` are prerequisites.
- Optional ECHO shadow observer is wired behind explicit feature flags with an HMAC-authenticated replay seal; the one-hour soak and latency gate remain pending.
- Optional NoCloud seed ISO generation with bounded inputs and read-only attachment in CLI and authenticated API VM launch paths.
- Optional K3s/containerd deployment plane for Control Center, NATS JetStream, CPU worker and agent orchestrator.
- Pinned KubeVirt v1.10.0 + CDI v1.67.0 install and checksum verification, with KVM hardware preflight and node schedulability gate.
- Kubernetes VirtualMachine definition for AetherOS Debian Live desktop with uploaded ISO and persistent ext4 overlay disk.
- Authenticated AETHER Control Center KubeVirt status/start/stop/migrate integration using projected short-lived service-account token and namespace-scoped Role.
- Direct Buildroot AetherOS boot with kernel/rootfs and writable qcow2 overlay.
- KVM when /dev/kvm is accessible; TCG fallback otherwise.
- Offline QCOW2 backup script with disk-open checks, integrity hashes and pre-restore backup.
- Buildroot external tree with Python control service, systemd unit, QEMU system and Linux-user emulator selections, and PREEMPT_RT kernel fragment.
- Buildroot TCG boot/service acceptance workflow.
- Debian live-build workstation image pipeline with XFCE profile, build-time Python virtual environment, health-gated Firefox autostart, and QEMU TCG acceptance marker that waits for the Control Center API and desktop browser process.
- QEMU TCG/QMP smoke test and multi-architecture QEMU launcher.
- Gaming preflight and guarded VFIO/IOMMU launcher; no automatic driver unbinding.
- eBPF exec tracepoint example and conservative meta-agent observe/analyse/simulate gate.
- Optional Compose profiles for Ollama, NATS, Redis, Prometheus, Grafana, Loki, Tempo and OpenTelemetry Collector.
- SPDX SBOM generation and GitHub build-provenance attestation workflow.

## Explicitly partial or hardware-gated

- VM lifecycle now uses QMP for pause/resume/powerdown/quit with verified process identity and signal fallback; guest recovery/restart supervision remains incomplete.
- A blank qcow2 disk is not a bootable guest. Guest installation, console access and end-to-end boot acceptance remain.
- Cloud-init provisioning requires cloud-localds and a guest image with the NoCloud datasource; it configures an existing guest and does not install an operating system.
- KubeVirt guest image is a persistent Debian Live desktop, not a conventional installed Debian system; VNC uses operator-side virtctl/virt-viewer, not browser-native streaming.
- KubeVirt manifests, authenticated HTTPS/NATS TLS, guest provisioning and live verification scripts are implemented, but no connected K3s/KVM host is available in this repository session. VMI boot, GUI session, persistence reboot, live migration, hardware acceleration and sustained uptime remain live-host acceptance gates.
- KubeVirt privileged namespaces and host-level virt-handler access require dedicated-node isolation, restricted RBAC and security review. VM launchers require a privileged Pod Security namespace; application services remain separately restricted.
- Control Center RBAC and API routes are source-tested but require a live KubeVirt cluster to validate token rotation, role bindings, VM start/stop and dashboard state refresh.
- Buildroot image must complete its CI build and boot test before packaged QEMU/systemd/PREEMPT_RT options can be called validated.
- Debian desktop ISO build and boot test are separate from Buildroot AetherOS.
- KVM acceleration requires a compatible host and successful KVM runner evidence.
- GPU worker supports an opt-in NVIDIA CUDA/cuDNN container with Docker device reservation; actual CUDA execution requires a compatible host driver and inference acceptance.
- VFIO GPU passthrough requires a suitable GPU, IOMMU grouping, safe host configuration and guest driver validation.
- PREEMPT_RT latency requires cyclictest/oslat evidence on target hardware; config presence is not a real-time guarantee.
- TPM measured boot, Secure Boot, dm-verity and LUKS are not complete. A new transactional OSTree staging helper now records the booted deployment, verifies the staged deployment, and supports fail-closed rollback both before and after booting an update; this is source/test coverage, not proof of a configured production OSTree remote, signed commit policy, bootloader health policy or successful reboot on a target host.
- eBPF sample has no production loader or adaptive scheduler.
- NATS JetStream task publishing and result retrieval are connected to the agent, CPU and GPU worker subjects; SQLite remains the local control-plane queue, while cross-backend retries/dead-letter orchestration remain incomplete.
- Ollama CPU service has a token-protected local prompt/status API and dashboard panel; model pull and quality/performance benchmark validation remain operator tasks.
- Cloud Hypervisor and Firecracker have standalone KVM-gated launch helpers and are now visible in the unified capability inventory; fleet-managed lifecycle adapters, process supervision, persistence and recovery remain unintegrated. Confidential VMs, signed model registry and GPU compute backends remain unintegrated.
- SBOM/provenance workflow does not yet prove reproducible builds or signed OS images.

## Acceptance gates

A subsystem is complete only when implementation, tests, operator interface, integration path and failure behavior are committed and verified. KubeVirt additionally requires a live KVM node, CDI storage import, guest desktop boot, VNC session and persistent reboot acceptance. CI success covers the tests that ran; it does not replace physical KVM, GPU, RT, TPM or guest-boot acceptance.
