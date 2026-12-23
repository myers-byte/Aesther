# Unified hypervisor inventory contract

AETHER now exposes a versioned, read-only inventory contract across its three
existing virtualization planes:

- **QEMU VMFleet** is the lifecycle authority for AETHER-managed local guests.
- **libvirt** remains an external, read-only observer. Its domains are not
  adopted into VMFleet and are not included in VMFleet admission accounting.
- **KubeVirt** remains managed by its own Kubernetes control plane. The
  inventory does not bypass its RBAC-scoped adapter.
- **Cloud Hypervisor** now has an AETHER-owned single-instance lifecycle
  adapter. It starts the VMM with a private Unix API socket, creates and boots
  a guest from operator-configured kernel and raw rootfs images, persists PID
  plus Linux process start-time identity, verifies the VMM API state, and
  performs identity-checked shutdown and reconciliation. Starts share the
  VMFleet admission lock and memory/vCPU/host-headroom policy.
- **Firecracker** has its own managed lifecycle for one microVM: start, pause,
  resume, snapshot, restore, stop and recovery after a restart. It is not part
  of VMFleet and has no guest network.

The control-center endpoint `GET /api/hypervisors` returns
`aether.hypervisor.inventory.v1`. Each backend is isolated: a failed observer
is represented as unavailable without hiding healthy backends.

## Contract guarantees

- Normalized instance identity, state, ownership and resource observations.
- Explicit backend lifecycle authority and capability declarations.
- No automatic migration, adoption, start/stop routing or resource aggregation
  across independently managed control planes.
- Existing `/api/vms`, `/api/libvirt` and `/api/kubevirt` endpoints remain
  available and unchanged.
- Inventory is observational; it does not claim that a backend is installed,
  reachable, accelerated or hardware-qualified merely because it is listed.

## Next adapter gates

Cloud Hypervisor and Firecracker have their own managers and are not
adapters behind this contract. Before either can join the managed fleet, each needs a
dedicated lifecycle adapter, process/socket identity verification, resource
admission integration, storage/snapshot semantics, network policy, guest
observability, crash recovery and backend-specific acceptance tests. Until
those gates pass, the contract reports them as not integrated and does not
route workloads to them.

## Managed Cloud Hypervisor adapter

Configure `AETHER_CH_KERNEL` and `AETHER_CH_ROOTFS` to absolute readable
regular files (kernel image and raw root filesystem). The adapter requires an
executable `cloud-hypervisor` and an accessible character-device
`/dev/kvm`. Optional `AETHER_CH_KERNEL_CMDLINE` overrides the conservative
default kernel command line.

Authenticated operator endpoints:

- `GET /api/cloud-hypervisor` — process-identity and VMM API inspection.
- `GET /api/cloud-hypervisor/preflight` — executable, KVM, kernel and rootfs readiness checks.
- `POST /api/cloud-hypervisor/start` — starts with bounded `memory_mib`
  and `cpus` request values; admission is serialized with QEMU VMFleet starts.
- `POST /api/cloud-hypervisor/pause` and `/resume` — authenticated guest
  pause/resume through the Cloud Hypervisor API after process identity checks.
- `POST /api/cloud-hypervisor/stop` — guest/VMM shutdown followed by
  verified process disappearance.
- `POST /api/cloud-hypervisor/reconcile` — verifies state without autostart
  or signalling an unverified process.

The adapter deliberately does not advertise networking, interactive
console, snapshots, migration, or Firecracker lifecycle control.
Cloud Hypervisor networking is not configured by this initial adapter; guests
are therefore not exposed as having host connectivity. Those features require
their own implementation and acceptance gates. A live KVM boot, real guest
shutdown, image compatibility, and host-restart recovery remain hardware-host
acceptance tasks; unit tests alone do not prove those behaviours.
