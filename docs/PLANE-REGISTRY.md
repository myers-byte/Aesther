# Plane registry
| Plane | Technology | Current evidence |
|---|---|---|
| Linux OS | Buildroot x86_64 | Initial build scaffold |
| Virtualization | QEMU KVM/TCG | Launcher and CI smoke |
| Real-time | PREEMPT_RT, rt-tests | Config fragment planned |
| Developer SDK | GCC, Clang, Rust, Go, Python | Devcontainer base |
| AI runtime | llama.cpp, ONNX, Ollama | Backend preflight |
| Agent orchestration | allowlisted Python jobs | Safe task interface |
| CPU workers | multiprocessing/cgroups | Scaffold |
| GPU workers | CUDA/ROCm/Vulkan | Hardware preflight |
| Gaming | Vulkan, Gamescope, Proton | Preflight |
| Storage | qcow2, virtio, io_uring | Basic virtio disk |
| Network | virtio-net | User networking |
| Security | SBOM, policy, attestation | Partial |
| Observability | host metrics, eBPF | Read-only observation |
| Meta control | observe/propose/verify | Observation only |
| Recovery | snapshots and rollback | Planned |
| Benchmark | stress-ng, fio, cyclictest | Script |
| Supply chain | CycloneDX/Syft | CI workflow |
| Multi-arch | x86_64, arm64, riscv64 | Planned |
| GitHub CI/CD | Actions | Portable workflow |
| Bare metal | self-hosted runners | GPU workflow scaffold |
| Digital twin | QEMU snapshot/replay | Planned |
