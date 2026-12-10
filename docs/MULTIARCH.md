# Multi-architecture status

Buildroot defconfig starting points exist for x86_64, AArch64 and RISC-V 64. Only x86_64 is currently wired into the default OS build workflow. ARM64 and RISC-V are experimental and require independent toolchain builds, kernel config validation, bootloader/firmware, QEMU machine selection and guest boot tests. PREEMPT_RT, BPF JIT/BTF and virtualization capabilities vary by architecture.
