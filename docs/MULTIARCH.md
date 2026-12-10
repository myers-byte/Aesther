# Multi-architecture VM targets

`scripts/run-multiarch-vm.sh` selects the system emulator and machine type for
x86_64, aarch64 and riscv64. x86_64 selects KVM automatically when accessible;
other architectures default to TCG unless KVM is explicitly requested and
available. TCG is portable and slow. Each guest disk must already contain a
bootable OS and architecture-compatible bootloader/firmware.

This is QEMU execution support, not a claim that AetherOS images are built for
all three architectures. The current Buildroot appliance image remains x86_64;
arm64 and riscv64 image defconfigs, kernel validation and boot artifacts remain
separate engineering gates.
