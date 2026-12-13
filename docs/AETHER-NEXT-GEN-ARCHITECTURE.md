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

A phase is complete only when tests, integration checks, rollback tests and evidence
are attached to the exact commit. No performance superiority claim is made without
comparative measurements on named hardware and workloads.
