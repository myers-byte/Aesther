# MVCF-X² integration record

Integration branch: feature/mvcf-x2-continuum-fabric
Baseline: 8470286fb8d4a6db980ff780531df0cf01aaa97c
Mode: additive companion package; existing AETHER files are not edited.

## Reuse map

| MVCF-X² concern | Existing AETHER owner |
|---|---|
| VM create/start/stop | VMFleet through authenticated /api/vms routes |
| Resource admission | VMFleet memory/vCPU admission and host/cgroup headroom |
| Hypervisor selection | Adaptive Realm Fabric and HypervisorInventory |
| Host telemetry | /api/host, /api/resources, /api/topology |
| Checkpoint primitives | Timelines and existing VM snapshot API |
| Multi-host view | Federation and /api/nodes |
| Identity and policy | AETHER operator authentication remains authoritative |
| Audit and integrity | Existing AETHER ledger remains authoritative |
| Existing UI | Standalone page added under ui/mvcf-x2/; no router patch |

## New isolated files

- src/mvcf_x2/service.py: local coordinator, AETHER adapter and SQLite metadata.
- src/mvcf_x2/__init__.py: package marker.
- docs/MVCF-X2.md: runbook and security boundary.
- ui/mvcf-x2/index.html: standalone operations page.
- tests/test_mvcf_x2.py: isolated contract and safety tests.
- scripts/mvcf-x2.sh: explicit operator launcher.

## Invariants

1. VCOs are flat siblings in MVCF metadata.
2. AETHER VMFleet remains the only VM lifecycle owner.
3. No second container runtime, hypervisor, identity database, metrics collector or scheduler is introduced.
4. Coordinator binds to loopback only in this release.
5. AETHER operator token is server-side; browser uses a separate MVCF token.
6. Unknown backend capability is unavailable, never silently treated as available.
7. Ubuntu VCO creation uses AETHER's Ubuntu 24.04 ARM64 image catalogue and machine_up job; a desktop is not accepted until its GUI is physically validated.
8. Presence lane metadata is not a remote transport.
9. Capsule metadata is not a full RAM/device snapshot.
10. Local HMAC CCI digests are not portable asymmetric signatures or TPM attestation.

## Stages

### Stage A: coordinator and Ubuntu desktop provisioning
Isolated service, metadata schema, local HMAC audit chain, AETHER machine planner and
machine_up job delegation, standalone operations page, Ubuntu 24.04 ARM64 desktop profile,
virtio GPU configuration and link to AETHER's existing QMP screen/WebSocket input path.
Sandbox VCOs use AETHER's existing sandbox policy and isolated network feature.

### Stage B: physical Ubuntu VDI qualification
Validate image checksum, cloud-init completion, guest-agent readiness, graphical login,
keyboard, pointer, resolution and sustained operation on the target phone and a second
ARM64 host. Measure memory, thermal and battery behaviour. Job completion alone does not
prove a usable desktop.

### Stage C: Continuum and CPF transport
Portable asymmetric CCI signing, peer enrollment, mutual authentication, durable epoch
leases and fencing, QUIC/WebRTC transport, remote execution and two-peer stale-writer tests.

### Stage D: STC and DCB hardware features
Qualify QEMU RAM/vCPU/device/vTPM state support, capsule versioning and integrity.
Prototype bounded DCB descriptors before claiming zero-copy. Use hardware doorbells,
SMMU and interrupt remapping only where firmware and kernel expose them.

## Current implementation status

| Capability | Status in this branch |
|---|---|
| MVCF VCO registry and contract metadata | Implemented in the companion coordinator |
| Ubuntu 24.04 ARM64 guest provisioning | Delegated to AETHER's existing machine planner and job runner |
| Ubuntu graphical desktop profile | Provisioning profile implemented; physical GUI acceptance pending |
| Virtio GPU and screen/input | Reuses existing AETHER guest feature and WebSocket screen implementation |
| Sandbox role | Delegates sandbox policy and isolated networking to AETHER |
| CPF presence lanes | Local token registry, expiry and revocation only |
| STC | Snapshot-reference manifests only; no full RAM/device capsule |
| CCI | Local HMAC digest only; no portable asymmetric identity |
| QCF, DCB, PTEDT, SDRF-X | Not implemented as independent hardware/control fabrics |
| Remote incarnation and split-brain fencing | Not implemented |

## Acceptance gates

- Existing repository files unchanged.
- Service uses Python standard library only.
- Invalid tokens, non-loopback binds, cross-origin mutations and malformed contracts rejected.
- VM lifecycle delegated to existing AETHER endpoints.
- Failed AETHER operations do not fabricate success.
- Existing regression suite remains green.
- Physical Ubuntu desktop acceptance recorded separately from emulator tests.

## Hardware constraints

A locked retail Android boot chain does not expose EL2/EL3 ownership to an ordinary app.
FastRPC does not imply arbitrary Hexagon DSP, GPU, ISP or modem passthrough. Software policy
cannot manufacture SMMU isolation, cache coloring, hardware doorbells or deterministic
execution. Android memory, battery and thermal limits remain enforced by Android.

No zero-latency promise is made. The goal is bounded, measured overhead with no duplicate
lifecycle authority.
