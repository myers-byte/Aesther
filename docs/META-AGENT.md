# Meta-agent and digital-twin safety contract

Run one evidence cycle with `python3 scripts/meta-agent.py --once`, or a
continuous observer with `python3 scripts/meta-agent.py --interval 10`.
Output is appended to `build/meta-agent.jsonl`.

The loop implements observe → analyse → propose → digital-twin gate → canary
decision → audit record. It is intentionally **observe-only**: no sysctl,
scheduler, cgroup, device-binding, service or kernel state is changed. Proposed
actions are advisory and require an independent human-approved executor before
any future actuation work is enabled. The current digital-twin model is a
conservative policy/schema gate, not a hardware-accurate simulator.

The eBPF source under `meta/ebpf` is an optional tracepoint example. It requires
a kernel with BPF support, BTF, bpftool/libbpf and suitable privileges; it is
not loaded automatically. Do not attach probes or grant BPF capabilities to
untrusted agents.
