"""Evidence-based status for the AetherOS requirement catalogue.

A catalogue entry is not evidence of installation. Statuses describe repository
implementation only; hardware-dependent features require host acceptance tests.
"""

from .program import program

FEATURES = [
    (
        "QEMU TCG fallback",
        "implemented",
        "QEMU launcher selects TCG when /dev/kvm is unavailable; host QEMU package required.",
    ),
    (
        "QEMU/KVM acceleration",
        "implemented",
        "CI boots, branches and promotes guests on /dev/kvm and compares speed with the host. Not tested on ARM64 KVM.",
    ),
    (
        "KubeVirt Kubernetes-native guest",
        "partial",
        "Pinned KubeVirt and CDI manifests, verified installers, persistent guest volumes and a least-privilege service-account adapter are present; live KVM cluster boot and storage persistence acceptance remain required.",
    ),
    (
        "KubeVirt Control Center integration",
        "partial",
        "Authenticated status, start, stop and operator-gated migration controls are wired to the projected Kubernetes service account; live cluster RBAC and UI acceptance remain required.",
    ),
    (
        "Cloud-init NoCloud guest provisioning",
        "partial",
        "Bounded NoCloud seed builder supports user-data, optional metadata and network-config; CLI and API VM launch paths attach the seed read-only. Guest NoCloud support and cloud-localds are required; this does not install an operating system.",
    ),
    (
        "QEMU VM lifecycle API",
        "partial",
        "Bearer-token-gated default and named-instance APIs provision isolated QCOW2 disks and start/stop/pause/resume guests; shutdown verifies PID/start-time identity and actual process exit. Host reboot recovery and live guest acceptance remain outstanding.",
    ),
    (
        "Multi-instance QEMU VM fleet",
        "partial",
        "Bounded fleet manager provisions named guests in isolated state/disk directories, serializes lifecycle admission, exposes authenticated controls, and reconciles persisted PID identity against QMP without autostart or process signals; live host-restart and multi-guest KVM acceptance remain outstanding.",
    ),
    (
        "Fleet-wide VM CPU/memory admission",
        "partial",
        "All API start routes serialize admission against aggregate configured memory and vCPU ceilings and fail closed on unverified peer state; budgets are policy ceilings, not host reservations, and live physical/cgroup capacity integration remains outstanding.",
    ),
    (
        "Guest serial console and QMP inspection",
        "implemented",
        "Serial log and live QMP observations, plus a live screen with keyboard and mouse in Studio. The serial console is read-only.",
    ),
    (
        "Read-only QEMU guest-agent channel",
        "partial",
        "QEMU boot attaches a private virtio-serial QGA socket; Debian Live and Buildroot image configurations include the agent package/service; an authenticated endpoint exposes only guest-info. Final image build and live handshake remain unverified.",
    ),
    (
        "Dynamic VM fleet resource admission",
        "partial",
        "Fleet admission caps configured budgets using live host MemAvailable, cgroup v2 memory headroom, CPU quota/cpuset budget and an explicit host reserve; no hard cgroup reservation or CPU affinity is applied.",
    ),
    (
        "Optional libvirt inventory",
        "partial",
        "A read-only local virsh observer exposes externally managed domain state and bounded resource metadata to the dashboard; libvirt lifecycle control and live host validation are intentionally not enabled.",
    ),
    (
        "Guest NAT networking and port forwarding",
        "partial",
        "QEMU user-mode NAT is configured for each guest; optional TCP host forwards are restricted to 127.0.0.1 and validated. TAP/bridge networking, guest isolation policy and live guest connectivity acceptance remain outstanding.",
    ),
    (
        "AetherOS direct boot",
        "partial",
        "Buildroot bzImage and rootfs.ext4 can be booted with a writable qcow2 overlay through the dashboard; image boot acceptance runs in the OS workflow.",
    ),
    (
        "Buildroot control-plane service",
        "partial",
        "External package installs the Python API, dashboard and systemd unit; final image boot acceptance remains a gate.",
    ),
    (
        "VFIO GPU passthrough",
        "hardware_gated",
        "aether host assign and release check isolation groups, disks in use and the active screen before binding vfio-pci; no physical device has been assigned.",
    ),
    (
        "SR-IOV/MIG/vGPU",
        "hardware_gated",
        "aether host slice and mig drive the kernel and nvidia-smi; tested against stand-ins only.",
    ),
    (
        "Buildroot AetherOS",
        "partial",
        "Systemd image packages the control API and QEMU system x86_64/AArch64/ARM/RISC-V64 plus Linux-user targets; TCG boot and service acceptance run in the OS workflow. Graphical workstation remains a separate Debian live image.",
    ),
    (
        "Debian XFCE desktop ISO",
        "partial",
        "Debian live-build pipeline is configured; image build and boot validation remain outstanding.",
    ),
    (
        "PREEMPT_RT kernel",
        "implemented",
        "Both AetherOS kernels are built with PREEMPT_RT, and the build fails if it is dropped. Delays on physical hardware are not measured.",
    ),
    (
        "CPU isolation and IRQ affinity",
        "partial",
        "Guests can be pinned to host CPUs and capped with cpu.max. Interrupt routing and isolated CPUs are not managed.",
    ),
    (
        "cyclictest validation",
        "hardware_gated",
        "scripts/rt-hardware-test.sh and an opt-in self-hosted PREEMPT_RT workflow run cyclictest; no target-hardware latency evidence has been recorded yet.",
    ),
    (
        "Secure Boot, signed UKI and dm-verity",
        "implemented",
        "scripts/build-trusted-image.py signs and seals AetherOS; CI boots it with enforced Secure Boot and confirms that a foreign signature and a changed block stop the boot. No physical machine tested.",
    ),
    (
        "TPM measured boot",
        "implemented",
        "aether attest signs and verifies boot measurements; CI detects a changed image, a replay and another TPM, using a software TPM. Manufacturer certificates are not checked.",
    ),
    (
        "LUKS data encryption",
        "implemented",
        "Per-guest encrypted disks. The key is stored beside the guest state on the host.",
    ),
    (
        "Control-center dashboard",
        "implemented",
        "Local dashboard serves host telemetry, resource telemetry, architecture catalogue and job status/results.",
    ),
    (
        "SQLite operator job queue",
        "partial",
        "Priorities, delays, deadlines, dependency graphs, idempotency keys, renewed leases with fencing, cancellation, approval, retries and verified backups are implemented and tested with competing and killed processes. Runs on one machine; long-running load has not been tested.",
    ),
    (
        "Authenticated UI operations",
        "implemented",
        "Operator POST actions require a constant-time checked Bearer token; cross-origin POSTs are rejected and job/action/authentication events are recorded in the bounded SQLite audit feed. Non-loopback binds require TLS 1.2+ and remote API/metrics reads are authenticated. Privileged host execution remains disabled pending capability-scoped approval.",
    ),
    ("Privileged host execution", "not_implemented", "Deliberately absent: no job runs a command on the host."),
    (
        "Agent-scoped access",
        "implemented",
        "An optional agent token may submit jobs and read its own; approval, retry and guest control stay with the operator, and guest-changing jobs from an agent wait for approval.",
    ),
    (
        "Workspace file jobs",
        "implemented",
        "Path-bounded, link-refusing, atomic UTF-8 file changes with conflict detection and restorable history.",
    ),
    (
        "Commands in disposable VM branches",
        "partial",
        "branch_command forks a checkpoint, runs one command and erases the copy. The live AetherOS acceptance test covers x86_64 and AArch64 in emulation; KVM has not been tested.",
    ),
    (
        "Linux package and service",
        "partial",
        "Debian packages for amd64 and arm64 run the control plane under its own account; CI installs, upgrades, rolls back and removes them on Ubuntu 24.04. Other distributions are untested and packages are not signed.",
    ),
    (
        "AI CPU inference",
        "partial",
        "Optional Ollama CPU service and bounded ONNX Runtime CPUExecutionProvider worker are wired; model availability, inference benchmarks and workload isolation remain operator tasks.",
    ),
    ("CUDA/ROCm/Vulkan inference", "not_implemented", "Registry references only; backend services absent."),
    (
        "Verified AI model registry and signing",
        "partial",
        "Local-only manifest verifies SHA-256, allowed formats and path containment; cryptographic signatures, remote provenance and model-serving workflow are not implemented.",
    ),
    (
        "Agent orchestrator",
        "partial",
        "NATS JetStream orchestrator runs in a restricted non-root container with a default-deny read-only tool policy; no LLM planner, MCP server, WASM tool sandbox or privileged executor.",
    ),
    ("Sandboxed tools/WASM", "not_implemented", "Wasmtime and gVisor are catalogued only."),
    (
        "CPU worker queue",
        "partial",
        "Bounded non-root CPU-only JetStream worker executes SHA-256, integer-sum and ONNX CPUExecutionProvider inference with explicit acknowledgements, heartbeat, bounded exponential retry and persisted dead-letter handling; per-workload cgroup placement and live NATS acceptance remain outstanding.",
    ),
    (
        "GPU worker queue",
        "not_implemented",
        "The JetStream worker is CPU-only. GPU inference runs through the AI engine instead.",
    ),
    (
        "NATS JetStream",
        "partial",
        "Authenticated API publishes bounded agent/CPU tasks and reads recent results plus persisted CPU/agent dead letters; workers use explicit acknowledgements, bounded retries, heartbeats, retention caps and delivery ceilings. Authenticated multi-tenant policy and live service acceptance remain outstanding.",
    ),
    (
        "Gaming mode",
        "partial",
        "Host preflight plus QEMU gaming-VM launcher with explicit VFIO/IOMMU checks; guest OS, Proton session and hardware passthrough still require deployment validation.",
    ),
    (
        "Microsoft 365 launchers",
        "partial",
        "Dashboard links to web applications; no installed PWAs or account integration.",
    ),
    (
        "Browser integration",
        "partial",
        "Firefox package in desktop profile; no browser profile manager or isolation service.",
    ),
    ("Developer SDK", "partial", "Desktop package baseline; no complete multi-language SDK provisioning profile."),
    (
        "CAD/BIM/scientific tools",
        "not_implemented",
        "Named in roadmap only; no installation profiles or example workspaces.",
    ),
    (
        "OpenTelemetry/Prometheus/Grafana",
        "partial",
        "Compose profiles provision Prometheus, Grafana, Loki, Tempo and an OTLP Collector; no app traces, log pipeline or dashboards yet.",
    ),
    (
        "eBPF self-observation",
        "implemented",
        "aether watch counts system calls and switches per process; aether fence drops a guest's traffic. CI runs both on a real kernel. Nothing adapts by itself.",
    ),
    (
        "Digital twin simulation",
        "partial",
        "Meta-agent includes a conservative policy/schema simulation gate; no hardware model or QEMU snapshot replay harness.",
    ),
    (
        "SBOM and provenance",
        "partial",
        "GitHub Actions workflow generates an SPDX SBOM and attests its provenance on main; signing/verification policy and a successful run remain to be confirmed.",
    ),
    (
        "Multi-architecture VM execution",
        "partial",
        "The VM manager runs native x86_64 and AArch64 guests, and the command-line launcher also selects riscv64. AetherOS images are built for x86_64 and AArch64. KVM on ARM64 hardware has not been tested.",
    ),
    (
        "Offline VM disk snapshots and rollback",
        "partial",
        "Offline snapshot/restore paths verify SHA-256 and qemu-img integrity, refuse open disks and preserve a pre-restore backup; the API inventory now verifies both digest and QCOW2 image integrity. End-to-end restore/reboot/persistence acceptance remains required.",
    ),
    (
        "Live guest checkpoint, fork, trial, promote and rewind",
        "partial",
        "Running guests branch with copy-on-write memory and disk overlays; trials rank candidate commands inside branches, and promotion or rewind swaps live state into the original guest. A live AetherOS acceptance test covers x86_64 and AArch64 in emulation; KVM and large-memory guests have not been tested.",
    ),
    (
        "Meta-agent observe/propose loop",
        "partial",
        "Runnable evidence-first loop records observations, proposals, policy simulation and canary decisions; automatic actuation is deliberately disabled.",
    ),
    (
        "Cloud Hypervisor",
        "partial",
        "KVM-gated standalone launcher plus unified inventory capability probe; fleet-managed lifecycle, process supervision, storage/snapshot and recovery acceptance remain outstanding.",
    ),
    (
        "Firecracker microVM",
        "implemented",
        "Managed start, pause, resume, snapshot, restore, stop and recovery of one microVM, tested on KVM in CI. No guest network.",
    ),
    (
        "Virtio-fs",
        "partial",
        "virtiofsd chroot-sandboxed launcher; guest mount and VM vhost-user integration require host configuration.",
    ),
    (
        "cgroup v2 resource enforcement",
        "partial",
        "Per-command cgroup leaf applies cpu.max, memory.max and pids.max; delegated-controller enforcement needs target-host tests.",
    ),
    (
        "OSTree/RAUC updates",
        "partial",
        "Explicit status, OSTree stage and RAUC inspect/install commands exist; bootloader integration, slot rollback and target acceptance remain required.",
    ),
    (
        "GitHub CI tests",
        "implemented",
        "Repository test suite, shell validation, Compose validation and container builds are enforced by GitHub Actions; each release candidate must pass on its exact commit.",
    ),
    (
        "cgroup v2 resource inspection",
        "implemented",
        "Read-only inspection of CPU quota, cpuset, memory and available controllers.",
    ),
    (
        "Heterogeneous CPU topology discovery",
        "implemented",
        "GET /api/topology reads online/allowed CPUs, core and thread topology, kernel CPU capacity clusters, cache sharing and NUMA cpulists from sysfs. Scheduling guidance is advisory; no affinity or host settings are changed.",
    ),
    (
        "CPU ISA capability discovery",
        "implemented",
        "GET /api/cpu/features reports the intersection of procfs ISA flags across process-allowed CPUs, including ARM NEON/FP16/DotProd/SVE2/SME and x86 AVX/AVX-512/AMX where exported. Feature discovery does not execute instructions or enable dispatch.",
    ),
    (
        "CPU workload placement simulation",
        "implemented",
        "Authenticated POST /api/placement/plan validates vCPU/SMT/memory contracts, respects process-allowed CPUs and observed cgroup memory headroom, and returns explainable capacity-aware placement proposals. No vCPU pinning or host policy is applied.",
    ),
    (
        "ECHO shadow observer",
        "partial",
        "Opt-in HTTP request/lifecycle observer records metadata only and continues the existing request path; a separate HMAC-authenticated seal verifies replay integrity. One-hour live soak and latency acceptance must pass before the feature is enabled outside CI.",
    ),
    (
        "Worker resource isolation enforcement",
        "partial",
        "Advisory interactive, balanced, batch and real-time profiles; no cgroup writes or process placement are enabled.",
    ),
    (
        "Standalone microkernel",
        "implemented",
        "Rust ARM64 kernel with capabilities, message passing, memory isolation, CPU budgets and four user-mode drivers; boots in QEMU in CI, contains six attacks and restarts crashed drivers. It does not run Linux programs, and no board has been tested.",
    ),
    (
        "Lattice hypervisor",
        "implemented",
        "ARM64 hypervisor in Rust; CI runs Linux, the microkernel and hostile machines side by side on emulated processors, and a running Linux forks six times. No disk or network devices, and no board has been tested.",
    ),
    (
        "Self-healing guests",
        "implemented",
        "A guarded guest is rewound to its last healthy checkpoint after a kernel crash or hang; tested by crashing a real kernel.",
    ),
    (
        "Moving checkpoints between machines",
        "implemented",
        "Content-addressed transfer over mutual TLS, off unless the receiver allows it; not tested with a live guest on two physical computers.",
    ),
    (
        "Hardware qualification",
        "implemented",
        "aether qualify on computers and Termux, and a lab in the Android app whose report the security chip signs; run in CI on emulated Android 14, not yet on a physical phone.",
    ),
    (
        "Guest hardware options and live controls",
        "implemented",
        "Hardware choices and live changes to memory, CPU, disk, network and screen are tested on real QEMU guests; see docs/VIRTUAL-MACHINE.md.",
    ),
    (
        "AI engine with CUDA, ROCm and Vulkan",
        "partial",
        "CPU and Vulkan ran a real model with llama.cpp in CI, Vulkan on a software driver. CUDA and ROCm have not run on a card.",
    ),
    (
        "AETHER Studio",
        "implemented",
        "Editor with live preview, code runs in guest copies, guest screen and local AI chat; driven in a browser against a live guest.",
    ),
    (
        "Paired machines",
        "partial",
        "Mutual TLS with pinned certificates and jobs that move when a machine disappears; tested with several nodes on one computer, not across a network.",
    ),
    ("Trusted execution environment", "not_implemented", "Needs an AMD SEV-SNP or Intel TDX server to build and test."),
    (
        "CPU mining",
        "not_implemented",
        "Deliberately absent: it costs more in electricity than it earns, and app stores and code hosts restrict it.",
    ),
    (
        "Energy from thermal noise",
        "not_implemented",
        "Physically impossible: a circuit at its source's temperature gains nothing. Battery power is measured, and signed readings from an external harvester are accepted.",
    ),
    ("Independent security review", "not_implemented", "Needs a reviewer who did not build this; see the guide."),
    (
        "Certified entropy source",
        "not_implemented",
        "Sensor and timing noise is measured with NIST SP 800-90B tests; certification needs an accredited laboratory. Guests use the host kernel's random numbers.",
    ),
]


def coverage():
    counts = {}
    for _, status, _ in FEATURES:
        counts[status] = counts.get(status, 0) + 1
    return {
        "features": [{"name": name, "status": status, "evidence": evidence} for name, status, evidence in FEATURES],
        "counts": counts,
        "total": len(FEATURES),
        "program": program(),
        "note": "Status is repository evidence, not proof of hardware deployment or production readiness.",
    }
