# AETHER-VM Ω³ architecture

Host control plane: Python HTTP API bound to 127.0.0.1:8787, static dashboard, SQLite allowlisted job metadata. VM plane: QEMU with KVM only when /dev/kvm is accessible; TCG is portable fallback. Guest OS: Buildroot x86_64 development image; Yocto is the product-distro candidate.

Twenty planes: OS, RT kernel, developer SDK, AI, agents, CPU workers, CPU topology, gaming, storage, network, security, observability, meta-control, recovery, benchmarks, supply chain, multi-architecture, CI/CD, bare metal, digital twin. GPU passthrough remains a separate hardware-gated VFIO device path; model inference is CPU-only. Dashboard labels are a catalog, not proof that each engine is installed.

VFIO requires firmware/kernel IOMMU, isolated groups, safe device reset, explicit PCI IDs and host recovery. CUDA/ROCm/Vulkan/MIG/SR-IOV depend on vendor hardware/drivers. Real-time guarantees require PREEMPT_RT and target measurements.

Guest desktop, app center, browser and remote console are separate milestones; current UI is the host dashboard. No arbitrary shell agent is exposed.


The Control Center exposes read-only kernel CPU topology, ISA features common to all allowed CPUs, and authenticated simulation-only workload placement proposals. These endpoints do not change CPU affinity, cgroups, IRQ routing, governors, or guest vCPU pinning.
