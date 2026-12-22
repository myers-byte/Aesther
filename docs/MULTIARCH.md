# Multi-architecture VM targets

The Control Center runs guests of the host's own architecture, x86_64 or
aarch64. `AETHER_VM_ARCH` selects another. KVM is offered only when the guest
and host architectures match. ARM64 disk boot uses UEFI firmware from the QEMU
install; `AETHER_ARM_FIRMWARE` overrides the path.

`scripts/run-multiarch-vm.sh` selects the system emulator and machine type for
x86_64, aarch64 and riscv64. x86_64 selects KVM automatically when accessible;
other architectures default to TCG unless KVM is explicitly requested and
available. TCG is portable and slow. Each guest disk must already contain a
bootable OS and architecture-compatible bootloader/firmware.

This is QEMU execution support. AetherOS images are built for x86_64 (`make os`)
and AArch64 (`make os-arm64`). RISC-V64 has no AetherOS image.
