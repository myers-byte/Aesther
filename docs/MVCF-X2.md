# MVCF-X² additive coordinator

MVCF-X² is an optional companion control plane for AETHER. It is separate from
the existing AETHER runtime and delegates VM creation, start, stop, snapshots,
authentication, telemetry and backend selection to AETHER.

## Included
- Flat sibling VCO metadata registry.
- VCO contracts and locally HMAC-signed CCI digests.
- AETHER machine-planner and machine_up provisioning adapter, plus existing VM lifecycle/snapshot endpoints.
- Presence-lane metadata with one-time token issuance, expiry and revocation.
- STC metadata records referencing snapshots created by AETHER.
- Operations overview aggregating AETHER VM, host, resource, hypervisor,
  realm-fabric, federation and timeline observations.
- Dedicated page at /ui/mvcf-x2/.

## Not implemented or not claimed
This is not a second hypervisor. This version does not provide QUIC/WebRTC
tunnels, full RAM/device checkpointing, cross-host migration, distributed
consensus, hardware TPM attestation, SMMU ownership, GPU/DSP/ISP passthrough,
cache coloring, hardware doorbells, zero-copy DCB or bare-metal EL2/EL3 boot.

Desktop-role VCOs use AETHER's Ubuntu 24.04 ARM64 image catalogue and machine_up
job, install ubuntu-desktop-minimal, request virtio graphics and configure GDM.
The operations page links to AETHER's existing QMP screen and WebSocket input
interface. Job completion is not proof that the graphical session is ready;
validate login, display, keyboard, pointer and sustained operation on the target
device. GDM autologin is enabled for the default Ubuntu cloud user so the local
authenticated VDI screen opens directly. Disable autologin before exposing a
guest to untrusted users or networks.

Sandbox-role VCOs use AETHER's existing sandbox policy and isolated networking.
The coordinator rejects non-AArch64 hosts for this ARM64 profile.

## Run
Requires Python 3.11+ and a running AETHER API. Install the repository package first:

    python3 -m pip install -e .

    export AETHER_API_URL=http://127.0.0.1:8787
    export AETHER_OPERATOR_TOKEN='existing-aether-operator-token'
    export MVCF_X2_ALLOWED_ORIGIN=http://127.0.0.1:8787
    python3 -m mvcf_x2.service

First start creates owner-only state under
~/.local/share/aether/mvcf-x2/, including operator.token and identity.key.
Paste the token from operator.token into the operations page. The service
refuses non-loopback binds. For remote use, establish an authenticated SSH
tunnel; do not expose port 8790 directly.

## Security and ownership
Lane tokens are stored as SHA-256 hashes; the raw token is returned once. MVCF metadata mutations are recorded in a local HMAC hash-chained audit log.
CCI digests use a local HMAC key and are integrity identifiers, not portable
public-key signatures or remote attestation. The AETHER operator token stays
server-side. The service uses a separate MVCF bearer token, exact-origin checks,
bounded JSON bodies and loopback-only binding.

No existing AETHER files, APIs, schemas, dependencies or startup paths are
modified by this package.
