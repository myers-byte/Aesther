# AETHER-VM Ω³ architecture
The 21 domains are Linux OS, virtualization, real-time, developer SDK, AI runtime, agent orchestration, CPU workers, GPU workers, gaming, storage, network, security, observability, meta-cognitive control, recovery, benchmarks, supply chain, multi-architecture, GitHub CI/CD, bare-metal and digital-twin simulation.
Portable CI uses QEMU/TCG. KVM is selected only when /dev/kvm is accessible. GPU passthrough requires a safe IOMMU group and explicit host-admin configuration; no script detaches a device automatically.
CUDA, ROCm, Vulkan, TensorRT and vLLM have distinct hardware/runtime constraints and are not interchangeable.
