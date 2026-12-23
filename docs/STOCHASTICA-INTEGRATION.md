# STOCHASTICA suite integration

The Control Center links to the suite and embeds it at `/stochastica/`. The API serves only files beneath the repository's `stochastica/` directory, with path-traversal rejection, no-store, nosniff, a same-origin CSP, and sensor permissions scoped to self.

## Fifteen technology additions

1. Isolated browser module workspaces (iframe boundary).
2. WebCrypto OS-backed CSPRNG.
3. SHA-256 digest primitive.
4. HKDF-SHA-256 key derivation.
5. AES-256-GCM authenticated encryption.
6. Ed25519 signing/verification (feature-gated by browser support).
7. IndexedDB evidence persistence.
8. Dedicated Web Worker digest execution.
9. Hash-chain evidence records.
10. Merkle root construction and verification.
11. BroadcastChannel module event bus.
12. Web Locks API capability probe.
13. PerformanceObserver telemetry.
14. WebAssembly integer-add execution and SIMD validation probes.
15. WebGPU WGSL compute dispatch/readback smoke test and AudioWorklet capability probe.

The runtime matrix runs small WebAssembly and WebGPU smoke tests when supported, plus API capability probes. It does not claim sustained GPU acceleration, production workloads, certification, or device support where only a capability probe is present.

## Entropy and cryptographic safety

Timing and sensor samples have no defensible min-entropy credit without source-specific characterization and validated health tests. The crypto lab therefore takes randomness only from `crypto.getRandomValues` and WebCrypto key generation. No FIPS validation, SP 800-90B certification or physical-entropy certification is claimed.

## Operational boundaries

- Microphone, camera, motion, WebGPU, Ed25519 and AudioWorklet depend on hardware, browser and permission.

## Capability matrix

The platform capability matrix is expanded to 30 capability-gated checks. In particular, WebGPU, Ed25519, AudioWorklet, Web Locks, and SIMD availability depends on the browser/runtime. A capability probe is not proof of acceleration, certification, or production readiness.


## Safety work

### HARVESTER v2 secure backend
`stochastica/harvester-secure.js` supplies bounded byte requests using only `crypto.getRandomValues`, including correct chunking at the WebCrypto 65,536-byte per-call limit. It provides HKDF-SHA-256 key derivation to a non-exportable AES-256-GCM key. The secure crypto lab uses this provider. Sensor and timing data remain uncredited; this is not an SP 800-90B entropy estimator or a claim of physical entropy harvesting. The defective v1 counter/sponge implementation is not enabled.

### Model registry
`scripts/model_registry.py` now fails closed for deployment verification, validates local-only paths and approved formats, requires SHA-256, rejects symlinks/path traversal, and supports registering an already-present local artifact. CI's `--allow-empty` mode is explicitly policy-only. The repository currently has no registered model weights; therefore model deployment is still unverified and `all_verified` remains false until a real artifact is supplied and registered.

### Browser validation
CI installs Chromium and runs `tests/browser/stochastica-smoke.mjs` against a local HTTP deployment. The smoke test opens the v19 workspace, then exercises the secure CSPRNG lab. This is real headless-browser execution, not a substitute for microphone/camera/motion testing on the Redmi Note 12 5G. Physical device validation remains an external gate.


### Active model

STOCHASTICA v19 (`stochastica/engineering.html`) is the only model shipped. Versions 6 to 8.2 were removed; they remain in the Git history.

`stochastica/harvester.html` adds an operator-facing source diagnostics panel for clock/touch telemetry and permission-gated microphone/motion signals. It reports heuristic repetition/adaptive-proportion alarms, routes audit digests through 32 SHA-256 diagnostic lanes, serializes audit-chain writes, verifies previous-hash linkage, computes RFC 6962-style SHA-256 Merkle roots for exact 64-event batches, verifies those roots, and exports evidence JSON. The 32 lanes are not Fortuna pools, and the panel does not generate cryptographic output from sensor data. It explicitly reports zero sensor entropy credit, no SHA-3/SHAKE implementation, and no six-estimator SP 800-90B assessment.

## Expanded runtime capability matrix

The original 15 runtime checks remain and 15 additional browser capabilities are now probed, for 30 total: SharedArrayBuffer/Atomics, OffscreenCanvas readback, gzip compression round-trip, TransformStream, MessageChannel, OPFS write/read/delete, storage quota, persisted-storage status, WebCodecs audio/video configuration, WebNN, WebTransport, scheduler.postTask, transferable worker buffers, and WebRTC API presence. These are live browser capability checks or small local smoke tests, not 15 newly deployed independent subsystems. Unsupported APIs are reported as unavailable rather than simulated.

The Chromium smoke test now additionally exercises the fingerprint-only seed display, HARVESTER audit sealing and verification, and completion of the 30-entry capability probe run. The CI workflow syntax-checks the new active HTML modules. Browser E2E and CI results are recorded by the workflow run associated with the PR head; no target-device claim is inferred from headless Chromium.
