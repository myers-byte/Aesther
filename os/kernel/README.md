# AetherOS kernel profiles

The Buildroot appliance kernel is a development target, not a certified hard
real-time kernel. The optional `aether-rt.fragment` enables PREEMPT_RT and
supporting observability/virtualization options on Linux 6.12.y.

## Merge and verify

Use Buildroot's kernel fragment setting
`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES` to merge this fragment into the
board kernel configuration. After `make linux-menuconfig` or a kernel build,
inspect `output/build/linux-*/.config` and require:

- `CONFIG_PREEMPT_RT=y`
- `CONFIG_HIGH_RES_TIMERS=y`
- `CONFIG_BPF_SYSCALL=y`
- `CONFIG_KVM=y` (host-capable x86_64 kernel)
- `CONFIG_VFIO_PCI=y` and `CONFIG_VFIO_IOMMU_TYPE1=y` where supported

Kconfig can drop unavailable symbols. CI must not infer RT support from the
presence of this fragment. Measure the booted kernel with cyclictest under
representative CPU, storage and network load. Hard real-time claims require a
defined deadline, worst-case latency evidence, target hardware and sustained
thermal/power validation.

## Boot profile

The example below is an operator-selected profile, not a universal default:

```text
isolcpus=2-7 nohz_full=2-7 rcu_nocbs=2-7 irqaffinity=0-1
```

CPU numbering must be derived from the actual topology. Do not copy these
ranges to a machine with a different CPU count or NUMA layout. Avoid
`idle=poll` and blanket C-state disabling unless power/thermal measurements
justify them. PREEMPT_RT does not make arbitrary userspace code hard real-time.
