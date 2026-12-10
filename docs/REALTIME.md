# Real-time plane
PREEMPT_RT is a kernel build/boot property, not a userspace switch. Apply the kernel fragment only to a compatible kernel and verify the resulting .config. CPU isolation, IRQ affinity, nohz_full and rcu_nocbs must be derived from the target topology.
Do not apply Intel-specific pstate/C-state parameters to AMD or ARM. Avoid idle=poll as a default due to power and thermal cost.
Measure cyclictest under representative stress and archive kernel, governor, IRQ, temperature, duration, percentiles and maximum latency. Never claim hard real-time without system-level proof.
