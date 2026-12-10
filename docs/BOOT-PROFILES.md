# Boot and real-time profiles

The real-time helper prints a conservative candidate only; it never edits GRUB, UEFI variables or kernel command lines. Review CPU topology, housekeeping cores, IRQ routing, firmware and workload before applying any parameter.

Do not blindly reuse the example isolcpus range. The supplied x86_64 parameters do not apply to all ARM64 or RISC-V boards. Intel-specific power-state parameters are intentionally not defaults; idle=poll is omitted because of its substantial power/thermal cost. A PREEMPT_RT kernel and cyclictest under representative load are required before making latency claims.
