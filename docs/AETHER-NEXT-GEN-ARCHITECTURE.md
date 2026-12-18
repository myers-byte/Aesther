# AETHER next-generation VM architecture

## Design objective

Evolve Aesther from a QEMU lifecycle dashboard into a hardware-aware virtualisation
and compute platform without replacing its proven guest execution backend. QEMU
remains the first execution backend; Aesther owns the policy, lifecycle, topology,
resource accounting, isolation contracts, telemetry and operator experience.

## Existing system boundaries (observed)

- Python HTTP control plane, token-gated operator actions and bounded SQLite job/audit store.
- QEMU/KVM with TCG fallback, QMP lifecycle control, QCOW2 snapshots and multi-architecture launch selection.
- Buildroot x86_64 AetherOS appliance target and separate Debian/XFCE desktop image pipeline.
- cgroup v2 read-only resource inspection plus a separate explicit per-command cgroup runner.
- NATS JetStream agent/CPU task lanes, local CPU AI services, optional observability stack.
- STOCHASTICA is served as a separate application surface and must remain isolated.
- Several advanced items remain partial, hardware-gated or catalogue-only; registry entries are not runtime evidence.

## Target architecture

1. Hardware Discovery Fabric — kernel/sysfs CPU topology, heterogeneous CPU capacity, per-CPU ISA flags intersected across the allowed set,
   NUMA, cache sharing, frequency ceilings, memory pressure, IOMMU/KVM and accelerator
   capabilities. Discovery is read-only and capability claims carry source/evidence.
2. Resource & Placement Planner — workload contracts for latency, throughput, memory,
   isolation and power. It produces explainable placement proposals and simulation
   results before any execution or host mutation.
3. Execution Backends — QEMU/KVM first; optional Cloud Hypervisor/Firecracker
   backends remain separate implementations behind one lifecycle contract. Never
   silently switch a running guest's backend.
4. Isolation Fabric — per-VM identity, namespaces/cgroups, seccomp/Landlock,
   least-privilege device access, signed capability grants and explicit human
   approval for host-affecting operations.
5. Adaptive CPU Runtime — topology-aware vCPU pinning, NUMA placement, CPU
   frequency/thermal observation, queue-aware CPU worker placement and bounded
   feedback. Begin in shadow mode; never apply a placement proposal without
   measured benefit, safety limits and rollback.
6. Deterministic Operations — append-only lifecycle events, stable VM identity,
   snapshot manifests, restore drills, reproducible configuration and replayable
   control-plane decisions. QEMU snapshot state is not assumed to be deterministic
   replay of guest execution.
7. AetherOS Platform — immutable/transactional OS updates, measured boot,
   verified root filesystem and architecture-specific images, each with boot evidence.
8. Operator Studio — live CPU topology map, VM fleet and per-guest resource
   telemetry, workload queue, health/evidence states, audit/replay view, safe
   configuration diff and explicit rollback controls.

## CPU technology strategy

- Discover CPU features from kernel and architecture interfaces rather than
  hard-code vendor names or ISA assumptions.
- On heterogeneous ARM, use kernel cpu_capacity where exposed; on hybrid x86, use
  exported topology/core-type hints and measured frequency/latency rather than
  assuming a particular core mapping.
- Respect online CPUs, process affinity, cpuset restrictions and cgroup quota before
  proposing placement.
- Keep performance and efficiency clusters advisory until a host-specific benchmark
  validates the policy. Never claim SVE2, SME, AMX, AVX-512 or accelerator support
  solely from a model string.
- Separate guest vCPU topology from host physical-core topology; avoid oversubscribing
  SMT siblings when the workload contract is latency-sensitive.

## Engineering sequence and gates

- Foundation A — Observe: topology discovery, capability evidence, API/UI display,
  fixture-driven tests, no host writes.
- Foundation B — Model: workload classes and placement proposals; compare against
  baseline traces with no actuation.
- Foundation C — Isolate: per-VM resource contracts and delegated cgroup lifecycle,
  hard-fail closed if controllers or permissions are missing.
- Foundation D — Execute: topology-aware vCPU/worker placement behind explicit
  opt-in, shadow comparison and automatic rollback.
- Foundation E — Validate: repeatable CPU, memory, storage, network and latency
  benchmarks; publish hardware/firmware/kernel manifests with results.
- Foundation F — Expand: optional microVM backend, transactional OS, measured boot,
  snapshot/restore drills and richer operator studio.


## Advanced CPU and virtualisation technology roadmap

### Heterogeneous CPU execution
- Build one host capability model from sysfs topology, per-CPU procfs feature flags,
  cgroup cpusets and quota, NUMA nodes, cache-sharing domains and thermal/frequency
  telemetry. A feature is dispatch-safe only when it is available to every CPU in
  the selected execution set.
- ARM paths may include NEON/ASIMD, FP16, DotProd, SVE/SVE2, SME/SME2, i8mm and
  BFloat16. SVE vector length and SME streaming-mode/ZA state need runtime OS
  capability checks; a procfs flag alone is not enough to enter those execution
  modes.
- x86 paths may include SSE4.2, AVX/AVX2, AVX-512, VNNI and AMX. AMX/AVX dispatch
  must validate OSXSAVE/XSTATE and per-thread permission/state, not only CPUID flags.
- RISC-V vector paths require hardware probing and vector-length discovery. Never
  compile the whole control plane for a single optional ISA; keep a portable baseline
  and dispatch isolated kernels only after verified capability checks.
- The current feature endpoint is observational. It does not execute instructions,
  choose optimized kernels, or prove that a guest receives the host ISA.

### vCPU, cache and NUMA placement
- Model QEMU emulator threads, vCPU threads and I/O threads as separate schedulable
  entities. Use QMP thread identifiers only after process identity and QMP state
  are verified.
- Prefer one vCPU per physical core for latency-sensitive profiles; use SMT only
  when the contract explicitly allows it and benchmarks show a benefit.
- Align guest NUMA cells and memory backends with host NUMA nodes. Keep vCPU/cache
  locality and memory locality in the same placement decision.
- Preserve housekeeping CPUs for host services, interrupts and kernel work; never
  assign every CPU to guests or real-time workloads.
- Consider LLC sharing, cache contention and memory bandwidth in addition to core
  count. CPU capacity is not a substitute for cache or memory-bandwidth telemetry.

### Real-time and low-jitter execution
- PREEMPT_RT, IRQ-thread priorities, IRQ affinity, housekeeping/isolated CPU sets,
  NO_HZ_FULL, RCU callback offload, locked memory, bounded I/O and priority-inversion
  controls form one coordinated profile. Enabling only isolated CPUs does not create
  a deterministic real-time VM.
- Introduce the profile only after kernel configuration verification, cyclictest,
  scheduler-latency and application-level tail-latency measurements. Thermal
  throttling, firmware, interrupt routing and power management remain part of the
  acceptance environment.
- Keep hard real-time claims hardware-gated; use soft real-time service objectives
  until the full platform is measured.

### Energy and thermal intelligence
- Prefer measured energy sources (RAPL/PMU counters, platform power telemetry,
  thermal zones and frequency residency) over CPU-capacity proxies. A lower-capacity
  core is not proof of lower energy use.
- Model thermal headroom, sustained frequency, power limits and workload duty cycle.
  A scheduler should avoid moving work to a nominally faster core if it causes
  sustained thermal throttling or worsens end-to-end energy per task.
- Any power-aware actuation must be opt-in, bounded, logged and reversible.

### Memory and I/O acceleration
- Evaluate NUMA-local memory, huge pages, virtio-mem, ballooning and KSM only with
  per-workload latency and fragmentation measurements. Never enable huge pages or
  memory deduplication globally as an unmeasured default.
- Use virtio-blk/virtio-scsi and io_uring/vhost paths where the guest and host
  support them. Keep I/O threads separate from latency-critical vCPUs and measure
  queue depth, tail latency and CPU cost.
- eBPF/Cilium, vhost-user and vDPA are optional dataplane paths with independent
  security and hardware gates, not prerequisites for the base VM.

### Isolation and confidential-compute boundary
- Each VM needs a stable identity, bounded CPU/memory/PID/I/O budget, private
  storage and network policy, delegated cgroup lifecycle, seccomp/Landlock and
  device allowlists. Missing controllers or permissions must fail closed.
- IOMMU/VFIO remains an explicit device-assignment workflow. Confidential guest
  technologies such as AMD SEV-SNP, Intel TDX and Arm CCA are capability-gated
  backends; detecting a CPU flag is not proof of firmware, kernel, hypervisor or
  guest support.
- Preserve independent lifecycle authority for QEMU VMFleet, external libvirt and
  Kubernetes/KubeVirt. A unified inventory does not imply cross-backend migration.

### Benchmark and proof standard
Every optimization is evaluated against an unoptimized baseline on the same
hardware, kernel, firmware, power profile and guest image. Record throughput,
p50/p95/p99 latency, CPU time, context switches, memory bandwidth, thermal
frequency residency, energy per completed task and failure/recovery behavior.
Use repeatable suites such as cyclictest/hackbench/schbench, stress-ng, perf,
fio and iperf3 where relevant. Publish raw artifacts and exact configuration.
No “surpasses existing architectures” claim is accepted without reproducible,
workload-specific comparative evidence.

A phase is complete only when tests, integration checks, rollback tests and evidence
are attached to the exact commit. No performance superiority claim is made without
comparative measurements on named hardware and workloads.
