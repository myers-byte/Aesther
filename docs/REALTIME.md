# Real-time engineering

PREEMPT_RT requires a compatible patched kernel and configuration; a boot argument alone is insufficient. Measure cyclictest on target hardware under representative load and record kernel, firmware, topology, governor, IRQ routing, duration and max latency. Derive isolcpus/nohz_full/rcu_nocbs/irqaffinity from actual CPU topology. SCHED_FIFO can starve the host and must be bounded and supervised. Do not apply Intel-specific idle/pstate flags to AMD or ARM. Hard real-time guarantees require end-to-end driver and hardware analysis.
