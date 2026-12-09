# GPU and gaming

Modes are none, cpu, cuda, rocm, vulkan, passthrough, sriov, mig, vgpu and auto. Host detection exists; complete GPU worker execution does not. VFIO requires IOMMU, safe group isolation, explicit PCI IDs, driver unbinding and reset validation. Do not pass through the active host display GPU without recovery. MIG and SR-IOV are vendor/hardware-specific.
