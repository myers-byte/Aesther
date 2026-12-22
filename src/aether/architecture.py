"""Aether architecture catalogue; entries are options, not claims of activation."""

PLANES = [
    ("os", "AetherOS desktop", "Buildroot baseline plus Debian/XFCE workstation image", "buildroot|debian-live", "os"),
    (
        "realtime",
        "PREEMPT_RT execution",
        "RT kernel profile; cyclictest evidence required",
        "kernel-config|rt-tests",
        "realtime",
    ),
    ("virtualization", "QEMU/KVM and TCG", "KVM when /dev/kvm is usable; otherwise TCG", "qemu-system|qemu-img", "vm"),
    (
        "kubernetes_virtualization",
        "KubeVirt guest plane",
        "Kubernetes-native VM lifecycle on hardware-KVM schedulable nodes",
        "k3s|kubevirt|cdi",
        "kubevirt-control",
    ),
    ("gpu", "VFIO and mediated GPU", "Passthrough only after IOMMU group and driver preflight", "vfio|iommu", "gpu"),
    (
        "ai",
        "Local inference runtimes",
        "llama.cpp/ONNX Runtime/Ollama selected by backend",
        "cpu|vulkan|cuda|rocm",
        "ai",
    ),
    ("agents", "Policy-governed agents", "Allowlisted tools, approval gate, audit", "python|policy", "agents"),
    ("cpu_workers", "CPU worker pool", "Bounded process workers and queue telemetry", "python|cgroups-v2", "workers"),
    (
        "cpu_topology",
        "Heterogeneous CPU topology",
        "Read-only kernel topology, capacity clusters, cache and NUMA discovery",
        "sysfs|cpu_capacity|numa",
        "cpu-topology",
    ),
    (
        "gaming",
        "Gaming session",
        "Gamescope, Mesa/Vulkan, Wine/Proton where supported",
        "mesa|vulkan|gamescope",
        "gaming",
    ),
    ("storage", "Storage acceleration", "io_uring, virtio-blk, optional ZFS datasets", "io_uring|zfs", "storage"),
    (
        "network",
        "Network dataplane",
        "virtio-net, nftables, optional Cilium/eBPF",
        "virtio-net|nftables|cilium",
        "network",
    ),
    (
        "security",
        "Host and guest security",
        "AppArmor/SELinux, Secure Boot and TPM integration",
        "apparmor|tpm2|secureboot",
        "security",
    ),
    (
        "observability",
        "Metrics and traces",
        "OpenTelemetry Collector and Prometheus-compatible metrics",
        "otel|prometheus",
        "observability",
    ),
    (
        "meta",
        "Meta-control loop",
        "Observe, propose, simulate, approve, canary, attest",
        "ebpf|policy|simulation",
        "meta",
    ),
    (
        "recovery",
        "Snapshot and rollback",
        "QEMU snapshots plus verified backup manifests",
        "qemu-img|restic",
        "recovery",
    ),
    (
        "benchmark",
        "Performance validation",
        "RT, CPU, storage, network and inference suites",
        "rt-tests|fio|iperf3",
        "benchmark",
    ),
    (
        "supply_chain",
        "Software supply chain",
        "SBOM, vulnerability scan and signed provenance",
        "syft|trivy|cosign|in-toto",
        "supply_chain",
    ),
    ("multiarch", "Multi-architecture", "x86_64, arm64 and riscv64 build/test matrix", "qemu-user|buildx", "multiarch"),
    ("cicd", "GitHub CI/CD", "TCG portable checks and opt-in hardware jobs", "github-actions", "cicd"),
    (
        "digital_twin",
        "Digital twin",
        "Deterministic VM snapshot/replay and scenario simulation",
        "qemu-snapshot|scenario-runner",
        "simulation",
    ),
]
ADDITIONAL = [
    ("Kata Containers", "Hardware-virtualized container isolation", "kata"),
    ("gVisor", "Userspace application-kernel sandbox", "gvisor"),
    ("Wasmtime", "WASI component runtime for agent tools", "wasmtime"),
    ("SPIRE/SPIFFE", "Workload identity and short-lived SVIDs", "spire"),
    ("Sigstore Cosign", "Artifact signing", "cosign"),
    ("in-toto", "Supply-chain step attestations", "in-toto"),
    ("Syft", "SBOM generation", "syft"),
    ("Trivy", "Vulnerability scanning", "trivy"),
    ("Cilium", "eBPF networking and policy", "cilium"),
    ("Envoy", "L7 proxy and service-edge policy", "envoy"),
    ("MinIO", "S3-compatible artifact storage", "minio"),
    ("ZFS", "Checksummed snapshots and replication", "zfs"),
    ("CRIU", "Linux process checkpoint/restore", "criu"),
    ("DMTCP", "Distributed multi-process checkpointing", "dmtcp"),
    ("OpenTelemetry Collector", "Vendor-neutral telemetry pipeline", "otelcol"),
    ("VictoriaMetrics", "Long-retention metrics backend", "victoriametrics"),
    ("Alertmanager", "Alert routing and deduplication", "alertmanager"),
    ("FluxCD", "GitOps reconciliation", "fluxcd"),
    ("K3s", "Lightweight Kubernetes", "k3s"),
    ("KubeVirt", "Kubernetes-native virtual machines with QEMU/KVM", "kubevirt"),
    ("CDI", "Persistent VM disk import and upload", "cdi"),
    ("libvirt", "Read-only inventory of externally managed local QEMU domains", "libvirt"),
    ("WASM Component Model", "Portable capability-scoped tool ABI", "wasm-components"),
]


def registry():
    return {
        "planes": [
            {
                "id": p[0],
                "name": p[1],
                "purpose": p[2],
                "requirements": p[3],
                "ui_section": p[4],
                "state": "capability-gated",
            }
            for p in PLANES
        ],
        "additional_technologies": [
            {"name": n, "role": r, "key": k, "state": "optional-not-installed"} for n, r, k in ADDITIONAL
        ],
        "counts": {"core_planes": len(PLANES), "additional_technologies": len(ADDITIONAL)},
    }
