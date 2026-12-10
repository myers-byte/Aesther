# Gaming VM operation

`scripts/gaming-vm.sh` starts an existing QCOW2 guest and selects KVM when accessible, otherwise TCG. TCG is a portability/smoke-test fallback, not a usable high-performance gaming accelerator.

For VFIO passthrough, the host operator must first enable IOMMU in firmware and the host kernel, inspect every device in the selected IOMMU group, bind the entire safe group to vfio-pci, and ensure no host display/storage/network function is detached. Then set `GPU=passthrough` and provide explicit `AETHER_VFIO_PCI_IDS`. The launcher validates PCI BDF syntax, group presence and VFIO device nodes; it does not unbind drivers, change host boot parameters, or detach devices. SR-IOV, MIG and vGPU require vendor/device support and are not implemented by this script.

Create the disk separately, for example:
`mkdir -p build && qemu-img create -f qcow2 build/aether-gaming.qcow2 64G`.
A bootable guest OS must be installed before the gaming session can run. Set `AETHER_GAMING_DISK` to select the disk.
