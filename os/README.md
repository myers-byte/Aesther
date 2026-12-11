# AetherOS Buildroot scaffold

This is an initial external-tree integration point for a minimal x86_64 image, not a boot-tested immutable distribution. Build on a supported Linux host after installing Buildroot prerequisites. Future work includes systemd, PREEMPT_RT, Wayland desktop, OSTree/RAUC, UKI/Secure Boot, TPM, dm-verity, LUKS and ARM64.


## Image acceptance gates and scope

AetherOS currently has a Buildroot x86_64 appliance target and a separate Debian live desktop ISO target. The CI release gates are configured to build each image, verify the PREEMPT_RT kernel configuration where applicable, boot the result with QEMU TCG, check the control service/dashboard assets and publish checksummed artifacts.

An image is accepted only when its build, checksum and QEMU boot-validation steps pass. This is a development appliance/desktop target, not an immutable or security-certified distribution. OSTree/RAUC, UKI/Secure Boot, TPM attestation, dm-verity, LUKS provisioning, ARM64 and physical hardware certification remain separate engineering targets and are not represented as delivered.
