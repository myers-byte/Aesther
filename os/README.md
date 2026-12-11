# AetherOS Buildroot scaffold

This is the Buildroot x86_64 AetherOS development target. The CI release gate builds the kernel and root filesystem, verifies CONFIG_PREEMPT_RT in the final kernel configuration, boots the image with QEMU TCG, checks the local control service and dashboard assets, and publishes checksummed artifacts. This is not an immutable or security-certified distribution. OSTree/RAUC, UKI/Secure Boot, TPM attestation, dm-verity, LUKS provisioning and ARM64 remain separate engineering targets and are not represented as delivered.
