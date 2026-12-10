# Platform and technology limits

- KVM requires a Linux host with virtualization extensions and accessible /dev/kvm. GitHub-hosted runners use TCG unless the runner explicitly exposes KVM.
- VFIO needs IOMMU support, safe group isolation, device reset support and host-admin preparation. Unsupported hardware cannot be made passthrough-capable by software.
- SR-IOV, NVIDIA MIG and vGPU are device/vendor-specific; they are not universal GPU slicing interfaces.
- PREEMPT_RT does not guarantee hard real-time. Firmware, drivers, IRQ routing, CPU topology and worst-case workload must be measured on target hardware.
- CUDA, ROCm, TensorRT, OpenVINO and Vulkan are distinct stacks.
- Secure Boot, TPM, dm-verity, LUKS and signed updates require a complete boot/update chain and recovery testing.
- Microsoft 365 web apps require user accounts and service terms. Proprietary desktop apps require valid licenses; none are bundled.
- A digital twin needs deterministic input capture and replay, not merely a QEMU snapshot.
