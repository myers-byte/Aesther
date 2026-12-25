# AETHER-VM local fleet operations

The local QEMU backend now supports the legacy `default` guest plus named,
isolated instances. Each named instance has its own directory under
`$AETHER_DATA_DIR/vms/instances/<id>`, its own `state/default.json`, QMP
socket, serial log and `disk.qcow2`. The default VM's existing state and disk
paths are preserved.

## Fleet capacity and identifiers

- `AETHER_VM_MAX_INSTANCES` controls the total fleet size including the
  default VM. It defaults to 8 and is bounded from 1 to 64.
- Instance IDs must match `[a-z][a-z0-9-]{0,30}`.
- New named guests are provisioned with a 4–512 GiB QCOW2 disk.
- Provisioning is serialized with a host-side file lock. A failed provision
  remains visible for inspection; the system does not silently delete partial
  disk artifacts.
- The API does not delete original guests. Only branches made with
  [Timelines](TIMELINES.md) can be erased.

## Authenticated API

All mutating routes require the configured operator Bearer token and same-origin
browser requests.

- `GET /api/vms` — fleet inventory and capacity.
- `POST /api/vms/create` — JSON `{"id":"build-agent","size_gib":16}`.
- `GET /api/vms/<id>` — lifecycle status.
- `POST /api/vms/<id>/start` — start the provisioned disk guest.
- `POST /api/vms/<id>/start-aetheros` — boot the Buildroot image overlay.
- `POST /api/vms/<id>/pause`, `resume`, `stop` — QMP lifecycle operations.
- `POST /api/vms/<id>/snapshot` — offline verified snapshot, JSON
  `{"name":"checkpoint"}`.
- `POST /api/vms/<id>/restore` — offline restore with exact
  `RESTORE:<name>` confirmation.
- `GET /api/vms/<id>/inspect` — QMP status, vCPU and block-device observations.
- `GET /api/vms/<id>/serial` — bounded read-only serial output.
- `GET /api/vms/<id>/agent` — authenticated, read-only QEMU Guest Agent `guest-info` query.

The original `/api/vm/*` endpoints remain supported for the default guest.

## Fleet resource admission

Every API start route (including the legacy default-VM routes) passes through
one fleet-wide admission lock. Starts are serialized while active allocations
are checked, so two simultaneous requests cannot both consume the same
remaining budget. Running and paused guests both count; stopped guests do not.

- `AETHER_VM_FLEET_MAX_MEMORY_MIB` sets the aggregate guest-memory budget; default 8192 MiB, or all of the memory if the computer has less.
- `AETHER_VM_FLEET_MAX_VCPUS` sets the aggregate vCPU budget; default is the host logical CPU count, capped at 64.
- The fleet inventory reports configured, allocated and available memory/vCPU budgets.
- A start is rejected before QEMU launch if it would exceed either budget.
- Admission fails closed if another fleet member has `unknown` or `unavailable` lifecycle state; an unverifiable guest is never treated as consuming zero resources.
- The budget is an admission-control ceiling, not a host reservation or proof of available physical RAM. Operators must size it below host/cgroup capacity and account for the host OS and other workloads.
- Every start also checks live `/proc/meminfo` `MemAvailable` and cgroup v2 `memory.max` minus `memory.current`, then subtracts `AETHER_VM_HOST_MEMORY_RESERVE_MIB` (default 1024 MiB). The effective memory ceiling is the minimum of configured fleet policy and current safe headroom.
- Dynamic host/cgroup memory is treated as incremental headroom: resident guest memory is already reflected in `MemAvailable`/`memory.current`, so the requested additional VM allocation is compared to current headroom without double-counting existing guests. The aggregate fleet policy budget is still enforced separately.
- The effective vCPU ceiling is capped by the visible cgroup CPU set/quota-derived budget as well as configured fleet policy. This is conservative admission control; it does not create CPU affinity or memory reservations.
- If host memory telemetry is unavailable, the dynamic memory ceiling is zero and new starts fail closed rather than assuming capacity.

## Guest networking

Each QEMU guest uses user-mode NAT and a virtio network device. Optional TCP
forwards are configured using `AETHER_VM_HOSTFWD`, a comma-separated list of
`HOSTPORT:GUESTPORT` pairs, for example:

    AETHER_VM_HOSTFWD=2222:22,8080:80

For a named VM, use its per-instance variable, formed by uppercasing the ID and replacing hyphens with underscores (for example `AETHER_VM_HOSTFWD_BUILD_AGENT`). This prevents two guests from inheriting identical host ports. The default guest uses `AETHER_VM_HOSTFWD`. Every forward binds the host side explicitly to `127.0.0.1`. Host ports must
be 1024–65535, guest ports 1–65535, duplicate host ports are rejected, and no
more than eight forwards are accepted. No wildcard/external host bind is
available through this setting. The guest must have the corresponding service
running and its own firewall configured.

This is user-mode NAT, not a bridged LAN connection. TAP/bridge networking,
VLAN policy, multi-tenant network isolation and live guest connectivity tests
remain separate engineering gates.

## Console and observability

QEMU serial output is directed to a dedicated per-instance file and exposed as
a bounded read-only log. The UI also displays QMP observations for VM state,
vCPU inventory and block devices. This is not an interactive serial terminal
or graphical VNC/SPICE console. Use an operator-managed virt-viewer/virtctl
path for graphical guest access where the selected hypervisor supports it.

## Acceptance boundaries

The fleet manager and API are code-level integrations. A production acceptance
run still needs to provision at least two guests on a real Linux host, boot
both, verify independent disks and QMP sockets, test their serial output and
loopback port forwards, stop/restart each guest, and verify snapshot/restore
persistence. KVM acceleration, AetherOS image boot, host-reboot recovery and
KubeVirt cluster acceptance remain distinct gates.

## Optional libvirt inventory

The dashboard exposes `GET /api/libvirt` as a read-only inventory of local
libvirt domains when `virsh` is installed. The default URI is
`qemu:///system`; `AETHER_LIBVIRT_URI` may select another local
`qemu:///` or test `test:///` URI. Remote transports are rejected.

The probe invokes only `virsh --readonly list --all --uuid` and
`virsh --readonly dominfo <validated-uuid>`, with bounded command timeouts
and a capped domain count. It does not adopt, start, stop, or modify domains.
Libvirt domains remain externally managed and are not counted as AETHER
VMFleet members. The local QEMU fleet remains the single lifecycle authority
for AETHER-managed guests; this observer is a visibility/integration layer,
not a second control plane.

## Host and service restart reconciliation

The control-plane startup path automatically runs a bounded reconciliation
before accepting API traffic. An operator can also request a fresh pass with
`POST /api/vms/reconcile` and the operator Bearer token. Each pass scans the
default guest and every safe, named instance directory. It validates the
persisted PID against Linux process start-time identity, then queries QMP for
live guests before accepting their running/paused state.

- A verified process and matching QMP state are marked reconciled.
- A QMP failure or mismatch is retained as `unknown`; fleet admission fails
  closed until an operator can re-establish trustworthy state.
- An unknown state can return to running/paused only after the recorded PID
  identity and QMP response are both verified.
- Stopped guests have only manager-owned stale QMP and guest-agent sockets
  removed.
- Reconciliation never autostarts guests and never sends process signals.
- It does not restore a guest after a host reboot; guests whose process identity
  no longer exists are recorded as stopped and require explicit operator start.

The endpoint is an operational state-reconciliation primitive, not proof of
host-reboot recovery, guest durability, or a live KVM acceptance run.

## Guest-agent channel

Both QEMU boot modes attach a dedicated virtio-serial port named
`org.qemu.guest_agent.0`. The host-side Unix socket is stored under each VM's
private `guest-agent/` directory (mode `0700`). The API exposes only a
read-only `guest-info` query through `GET /api/vms/<id>/agent`, and that route
requires the operator bearer token even on loopback.

Both AetherOS image build paths now include the guest agent: Debian Live installs
`qemu-guest-agent`, while the Buildroot defconfig enables
`BR2_PACKAGE_QEMU_GUEST_AGENT` and installs a systemd unit bound to the virtio
port device. An absent or unresponsive agent is reported as unavailable; it does
not fail VM boot. The client has a bounded timeout and response size.
`guest-exec` runs only inside [Timelines](TIMELINES.md) branches, never in an original guest. File transfer, guest shutdown, and filesystem
freeze/thaw commands are intentionally not exposed. This is host-channel
integration and image-build configuration. The Debian Live and Buildroot QEMU TCG boot-acceptance scripts now attach the
same virtio-serial channel and require successful `guest-ping` and `guest-info`
responses, including a guest-agent version, before reporting boot acceptance.
The corresponding CI workflows therefore exercise the real guest channel when
they run. Until those exact-head image builds and boot jobs pass, a live
handshake is still unverified.

## Real KVM multi-guest acceptance

On a dedicated Linux host with a readable/writable `/dev/kvm`, QEMU, qemu-img,
and a completed Buildroot AetherOS image, run:

```bash
./os/build-os.sh
python3 scripts/kvm-fleet-acceptance.py --timeout 240 --memory-mib 512 --cpus 1
```

The acceptance runner provisions two independent fleet members and boots both
from the same immutable Buildroot rootfs through separate writable QCOW2
overlays. It requires a successful QEMU Guest Agent handshake and QMP running
state for each guest, verifies that pausing/resuming one guest does not pause
its peer, checks aggregate fleet resource accounting, stops both guests, and
verifies snapshot SHA-256, QCOW2 integrity and restore. It writes
`build/kvm-fleet-acceptance/report.json` and per-guest serial logs.

The manual GitHub Actions workflow `AetherOS KVM multi-guest acceptance`
runs this same test on a runner labeled `self-hosted, linux, kvm` and uploads
the evidence. A source-code or hosted TCG pass is not a substitute for this
hardware acceptance. No KVM result is claimed until that workflow has run on
an actual KVM-capable host.
