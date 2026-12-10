# eBPF self-observation
Read-only diagnostics require CONFIG_BPF, CONFIG_BPF_SYSCALL, BTF and bpftool/bpftrace. Attach only reviewed programs to approved hooks. Process and command metadata may be sensitive. Do not allow autonomous agents to load arbitrary BPF programs or attach scheduler/security hooks.
