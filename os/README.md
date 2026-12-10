# AetherOS Buildroot scaffold

Buildroot external tree currently defines x86_64, AArch64 and experimental RISC-V 64 defconfigs. Build with `AETHER_ARCH=x86_64|aarch64|riscv64 make os` on a supported Linux build host. The architecture defconfigs and kernel fragments are starting points; they are not yet boot-tested.

This is not yet a production immutable distribution. Outstanding work includes validating PREEMPT_RT support on each architecture, desktop packages, OSTree/RAUC transactional updates, UKI/Secure Boot, TPM measured boot, dm-verity, LUKS provisioning, signed updates and rollback tests.
