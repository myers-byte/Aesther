# Unified hypervisor inventory contract

AETHER now exposes a versioned, read-only inventory contract across its three
existing virtualization planes:

- **QEMU VMFleet** is the lifecycle authority for AETHER-managed local guests.
- **libvirt** remains an external, read-only observer. Its domains are not
  adopted into VMFleet and are not included in VMFleet admission accounting.
- **KubeVirt** remains managed by its own Kubernetes control plane. The
  inventory does not bypass its RBAC-scoped adapter.
- **Cloud Hypervisor** and **Firecracker** now appear as optional standalone
  launch capabilities when their executable and accessible `/dev/kvm` are
  present. They are not yet VMFleet-managed and no guest inventory is claimed.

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

Cloud Hypervisor and Firecracker remain opt-in standalone launchers, not
managed adapters behind this contract. Before either can join the managed fleet, each needs a
dedicated lifecycle adapter, process/socket identity verification, resource
admission integration, storage/snapshot semantics, network policy, guest
observability, crash recovery and backend-specific acceptance tests. Until
those gates pass, the contract reports them as not integrated and does not
route workloads to them.
