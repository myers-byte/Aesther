# AETHER native stack integration

The native stack is an additive, opt-in guest-process runtime composed of:

- **VSL / HYDRA** — typed resource lanes, revocable leases, capability-checked cooperative tasks.
- **STRATUM** — validated, content-addressed `.agen` genome manifests and registered Python entrypoints.
- **FABRIC** — desired-state capsule reconciliation and quota partitions.
- **ECHO** — an adapter into the existing authenticated append-only ECHO journal.
- **COGNITION** — bounded TinyMLP training/inference, local LatentBus and agent loop.
- **STUDIO** — fixed-timestep scene updates with bounded catch-up.
- **ENCLAVE** — process-local authenticated sealed contexts and an optional external attestor interface.
- **SELF protocol** — signed data-manifest fork/merge with explicit conflict detection.

## Activation

The runtime is disabled by default. Set `AETHER_NATIVE_ENABLED=1` in the guest service environment and restart the AETHER control service. The existing authenticated operator API exposes:

- `GET /api/native/status` — runtime state and explicit authority boundaries.
- `POST /api/native/step` — bounded cooperative scheduler step; JSON body `{"max_tasks":1}` (1–100).
- `POST /api/native/reconcile` — reconcile registered desired capsule manifests.

These POST operations require the existing operator bearer token and same-origin policy. No client-supplied Python code is loaded. Capsule entrypoints must be registered by trusted in-process application code before a genome can be deployed.

## Authority and security boundaries

This integration does **not** replace QEMU/KVM, libvirt, KubeVirt, cgroups, VFIO, host scheduling or the existing Aesther VM lifecycle. VSL capacities are logical guest-runtime accounting units; they are not measured physical silicon capacity and do not reserve host CPUs/GPUs. Hydra is a cooperative in-process scheduler, not a hardware microkernel.

Capability MACs are process-local and are not portable credentials. Never accept serialized capabilities from a browser, guest network peer or federation partner. Rights are scoped and attenuable; no host privilege is implied.

The enclave implementation authenticates in-memory context integrity but does not encrypt durable data or provide a TEE. Hardware attestation is unavailable unless a separately reviewed attestor is configured. SELF fork/merge transports bounded signed JSON manifests only; it never copies executable code, credentials, runtime memory or privileges. Federation transport and peer trust are not implemented by this layer.

The ECHO adapter reuses the existing journal and HMAC seal. ECHO's synchronous durability overhead and failure behavior remain governed by the existing ECHO shadow policy. The native runtime does not silently enable ECHO or change its existing mode.

## Rollback

Unset `AETHER_NATIVE_ENABLED` (or set it to `0`) and restart the service. The native runtime is not constructed; all existing Aesther VM, worker, JetStream, KubeVirt and STOCHASTICA paths remain unchanged.

## Validation

Run:

```bash
pytest -q tests/test_aether_native.py tests/test_aether_echo.py tests/test_api_operations.py
```

This validates the native runtime primitives and API compatibility. It does not prove host-level KVM/VFIO/GPU actuation, real-time determinism, TEE attestation, distributed federation, or production readiness of the AetherOS images.
