# Multi-architecture VM targets

`scripts/run-multiarch-vm.sh` selects the system emulator and machine type for
x86_64, aarch64 and riscv64. x86_64 selects KVM automatically when accessible;
other architectures default to TCG unless KVM is explicitly requested and
available. TCG is portable and slow. Each guest disk must already contain a
bootable OS and architecture-compatible bootloader/firmware.

This is QEMU execution support. AetherOS images are built for x86_64 (`make os`)
and AArch64 (`make os-arm64`). RISC-V64 has no AetherOS image.
