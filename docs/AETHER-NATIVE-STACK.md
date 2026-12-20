# AETHER native stack integration

The native stack is an additive, opt-in guest-process runtime composed of:

- **VSL / HYDRA** — typed resource lanes, revocable leases, capability-checked cooperative tasks.
- **STRATUM** — validated, content-addressed `.agen` genome manifests and registered Python entrypoints.
- **FABRIC** — desired-state capsule reconciliation and quota partitions.
- **ECHO** — a hash-chained virtual-time scheduler/event journal with deterministic replay into an identically initialized runtime, plus an adapter into the existing authenticated append-only ECHO journal.
- **COGNITION** — bounded TinyMLP training/inference, local LatentBus and agent loop.
- **STUDIO** — fixed-timestep scene updates with bounded catch-up.
- **ENCLAVE** — process-local authenticated sealed contexts and an optional external attestor interface.
- **SELF protocol** — signed data-manifest fork/merge with explicit conflict detection.

## Activation

The runtime is disabled by default. Set `AETHER_NATIVE_ENABLED=1` in the guest service environment and restart the AETHER control service. The existing authenticated operator API exposes:

- `GET /api/native/status` — runtime state and explicit authority boundaries.
- `POST /api/native/genomes/register` — register a validated manifest using only the trusted built-in `status-probe` entrypoint; arbitrary code and elevated self-declared rights are rejected.
- `POST /api/native/step` — bounded cooperative scheduler step; JSON body `{"max_tasks":1}` (1–100).
- `POST /api/native/reconcile` — reconcile registered desired capsule manifests.

These POST operations require the existing operator bearer token and same-origin policy. No client-supplied Python code is loaded. Capsule entrypoints must be registered by trusted in-process application code before a genome can be deployed. The default issuer grants only the declared `compute` right and rejects additional rights; elevated capabilities require a trusted in-process issuer.

## Authority and security boundaries

This integration does **not** replace QEMU/KVM, libvirt, KubeVirt, cgroups, VFIO, host scheduling or the existing Aesther VM lifecycle. VSL capacities are logical guest-runtime accounting units; they are not measured physical silicon capacity and do not reserve host CPUs/GPUs. Hydra is a cooperative in-process scheduler, not a hardware microkernel.

Capability MACs are process-local and are not portable credentials. Never accept serialized capabilities from a browser, guest network peer or federation partner. Rights are scoped and attenuable; no host privilege is implied.

The enclave implementation authenticates in-memory context integrity but does not encrypt durable data or provide a TEE. Hardware attestation is unavailable unless a separately reviewed attestor is configured. SELF fork/merge transports bounded signed JSON manifests only; it never copies executable code, credentials, runtime memory or privileges. Federation transport and peer trust are not implemented by this layer.

The native ECHO keeps a bounded in-memory hash chain and can replay recorded virtual-clock advances, explicit event emissions and scheduler steps into an identically initialized runtime. Replay verifies scheduler step counts. Task code must be deterministic; external I/O, randomness and wall-clock effects must be recorded as explicit inputs. This is not transparent process checkpoint/restore. When the existing ECHO shadow service is enabled, an adapter forwards records into its authenticated journal and HMAC seal. Adapter failures are surfaced as observer errors and do not alter task execution. The native runtime does not silently enable ECHO or change its existing mode.

## Rollback

Unset `AETHER_NATIVE_ENABLED` (or set it to `0`) and restart the service. The native runtime is not constructed; all existing Aesther VM, worker, JetStream, KubeVirt and STOCHASTICA paths remain unchanged.

## Validation

Run:

```bash
pytest -q tests/test_aether_native.py tests/test_aether_echo.py tests/test_api_operations.py
```

This validates the native runtime primitives and API compatibility. It does not prove host-level KVM/VFIO/GPU actuation, real-time determinism, TEE attestation, distributed federation, or production readiness of the AetherOS images.
