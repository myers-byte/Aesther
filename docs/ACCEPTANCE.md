# Acceptance evidence and release gates

## Portable CI
- Python compile and pytest suite.
- Shell syntax checks and 21-plane structural inventory.
- QEMU TCG process startup and qcow2 image metadata smoke.
- AI CPU preflight, allowlisted agent/worker tests and CycloneDX SBOM artifact.

## OS
- Buildroot image build completes.
- Image boots under QEMU with serial login.
- systemd reaches target and required services pass health checks.
- AArch64 and RISC-V each build and boot on their own supported QEMU machine profiles.

## Virtualization and GPU
- KVM runner proves accessible /dev/kvm and QEMU KVM process/guest boot.
- VFIO requires IOMMU isolation, reset support, guest driver validation and recovery.
- CUDA, ROCm and Vulkan require separate vendor-specific inference/render tests.

## Real-time
- Confirm running PREEMPT_RT kernel, CPU topology, IRQ affinity and governor.
- Archive cyclictest under representative stress with duration, percentiles, max latency, kernel, firmware and thermal conditions.
- No hard-real-time claim without system-level worst-case evidence.

## Security and recovery
- Verify Secure Boot chain, TPM quote, dm-verity rootfs, LUKS volume, signed update and rollback independently.
- Test API authentication/authorization and agent approval/audit.
- Backup and restore guest disks while powered off; validate recovered guest boot.

## User-facing functionality
- Desktop boots with launcher, terminal, file manager, settings, browser and app centre.
- Dashboard manages VM lifecycle, console, profiles, workers, logs, metrics and recovery.
- Microsoft web apps open with user-controlled sign-in; licensing and web feature limitations documented.
- Engineering/CAD/BIM projects open, save and export validated sample files.

A config declaration, directory, workflow definition or documentation page is not runtime proof.
