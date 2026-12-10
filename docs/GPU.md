# GPU / VFIO
Run scripts/gpu-preflight.sh and scripts/vfio-preflight.sh PCI_BDF. The latter is read-only and enumerates the IOMMU group. VFIO assignment requires all relevant group devices to be safely isolated and host display/storage dependencies considered.
SR-IOV, MIG and vGPU are vendor/device-specific. No universal implementation exists for arbitrary GPUs.
