# STOCHASTICA-Ω v7 convergence integration

## What was integrated

- The uploaded Convergence v6 and Autonomous v6 HTML applications are preserved byte-for-byte under `stochastica/legacy/`.
- A dedicated suite shell provides isolated iframe workspaces for each edition, a secure crypto lab, and a 15-item browser-runtime capability matrix.
- Aesther's Control Center links to the suite and embeds it at `/stochastica/`.
- The Aesther API serves only files resolved beneath the repository's `stochastica/` directory, with path-traversal rejection, no-store, nosniff, a restrictive same-origin CSP, and sensor/microphone permissions scoped to self.
- A browser WebCrypto lab implements OS CSPRNG bytes, HKDF-SHA-256, non-exportable AES-256-GCM keys, AES-GCM authenticated round-trip, Ed25519 sign/verify where supported, dedicated-worker SHA-256, IndexedDB read/write, hash-chain and Merkle-root checks, and performance observation.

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

The pasted Harvester v1 and sensor/timing paths in the legacy applications are not accepted as cryptographic entropy providers. Their estimates are not a validated SP 800-90B assessment. In particular, timing-derived bytes and environmental sensor samples have no defensible min-entropy credit without source-specific characterization and validated health-test procedures. The new crypto lab therefore sources cryptographic randomness only from `crypto.getRandomValues` and WebCrypto key generation. It deliberately does not mix unvalidated sensor values into key material or label them as credited entropy.

The v1 code also contains a counter-overlap risk in its AES-CTR squeeze loop: encrypting 32 zero bytes consumes two AES counter blocks, but incrementing the stored counter by one for the next call reuses the second counter block. Its 1 MiB threshold resets the counter rather than performing a proven reseed. The v1 "SHA-3" path relies on browser WebCrypto SHA-3 support that is not broadly available and falls back to SHA-256, so the advertised SHA-3 sponge is not guaranteed. These defects are why that code is retained as an audit input rather than activated as a security source.

## Operational boundaries

- The two legacy applications remain isolated. Their internal models, stores, workers, and ledgers are not merged into one mutable state store; this avoids collisions and accidental state corruption between two distinct v6 codebases.
- The new shell is an integration surface, not proof that all legacy buttons or hardware paths work on every browser.
- Microphone, camera, motion, WebGPU, Ed25519, and AudioWorklet are hardware/browser/permission-gated.
- The v6 HTML scripts pass Node syntax checking. Browser interaction and hardware-dependent paths require runtime testing on a secure-context deployment and target device.
- No FIPS validation, NIST SP 800-90B certification, physical entropy certification, or 100% operational claim is made.


## Unified runtime coordinator (v8 integration layer)

The operator shell now hosts a shared, versioned runtime contract for both original engines. Each engine publishes a one-second, read-only summary through a same-origin postMessage adapter. The shell verifies protocol, frame identity, app identity, sequence monotonicity, finite numeric fields, and expected data shape before accepting a snapshot. Duplicate/out-of-order sequence numbers are dropped. Raw sensor samples, reservoir vectors, model weights, keys, and each engine's persistence remain inside the originating frame.

The shared control plane can issue explicit arm/disarm commands to both engines; each engine still owns its own sentinel state and audit behavior. The shell aggregates the latest summaries, emits a BroadcastChannel event for other same-origin operator tabs, and writes a bounded-rate append-only telemetry journal to IndexedDB. Web Locks serialize journal writes when available. Persistence is optional and failure does not block engine loops. A PerformanceObserver records long tasks when the browser exposes that API.

This is an integration boundary, not a destructive merge of the two distinct reservoir algorithms. It avoids duplicating either engine's core computation and keeps telemetry/control asynchronous. The one-second reporting interval adds bounded messaging and journal overhead; the IndexedDB journal retains at most 512 recent summaries. It is not a proof of zero latency. The engine-specific wiring delegates to one shared adapter implementation to avoid duplicated bridge logic. Sensor access, cryptographic keys, and full model-state synchronization are intentionally not shared. The runtime UI reports only engine summaries and does not claim hardware validation.

The platform capability matrix is expanded to 30 capability-gated checks. In particular, WebGPU, Ed25519, AudioWorklet, Web Locks, and SIMD availability depends on the browser/runtime. A capability probe is not proof of acceleration, certification, or production readiness.


## Runtime adapter verification

The CI suite now executes the shared adapter in a Node VM harness in addition to syntax-checking it. The harness verifies the telemetry envelope and cadence, same-origin parent-only command acceptance, valid arm/disarm delivery, and rejection of cross-origin, non-parent, unknown-action, and malformed-ID messages. This is a protocol-level test; it does not replace end-to-end browser tests or target-device validation.


## Four-gate closure work

### Shared engine contract
The shared adapter validates the telemetry payload before publishing, enforces same-origin parent-only commands, rejects duplicate command IDs, and returns an explicit command result to the operator shell. The shell verifies the sending iframe and origin before accepting the result and reports completion only after both engine frames acknowledge. This is coordinated control and telemetry; it does not fuse the engines' reservoir weights or raw sensor state.

### HARVESTER v2 secure backend
`stochastica/harvester-secure.js` supplies bounded byte requests using only `crypto.getRandomValues`, including correct chunking at the WebCrypto 65,536-byte per-call limit. It provides HKDF-SHA-256 key derivation to a non-exportable AES-256-GCM key. The secure crypto lab uses this provider. Sensor and timing data remain uncredited; this is not an SP 800-90B entropy estimator or a claim of physical entropy harvesting. The defective v1 counter/sponge implementation is not enabled.

### Model registry
`scripts/model_registry.py` now fails closed for deployment verification, validates local-only paths and approved formats, requires SHA-256, rejects symlinks/path traversal, and supports registering an already-present local artifact. CI's `--allow-empty` mode is explicitly policy-only. The repository currently has no registered model weights; therefore model deployment is still unverified and `all_verified` remains false until a real artifact is supplied and registered.

### Browser validation
CI installs Chromium and runs `tests/browser/stochastica-smoke.mjs` against a local HTTP deployment. The smoke test waits for live telemetry from both engines, issues arm/disarm and waits for their acknowledgements, then exercises the secure CSPRNG lab. This is real headless-browser execution, not a substitute for microphone/camera/motion testing on the Redmi Note 12 5G. Physical device validation remains an external gate.


### Legacy vault disposition
The original v6 sources contain legacy key/OTP paths that are not suitable for cryptographic use: sensor-derived pool credit is not established by a validated source assessment, and key-display behavior is not appropriate for a production secure vault. The original files are preserved for audit and comparison, not activated as the secure vault. The active v7-safe forks disable those legacy key/OTP controls. Use the isolated WebCrypto lab for OS-CSPRNG-backed operations; its seed display is fingerprint-only and its seed buffer is zeroized after HKDF derivation.


## HARVESTER safe diagnostics and active engine forks

The original `stochastica-v6.html` and `stochastica-omega-v6.html` artifacts remain preserved unchanged. The operator shell now loads separate v7-safe forks. In those active forks, sensor-derived entropy credit is forced to zero and the legacy key/OTP controls are disabled; cryptographic operations are routed to the isolated WebCrypto lab. This avoids presenting heuristic health/statistical output as credited entropy.

`stochastica/harvester.html` adds an operator-facing source diagnostics panel for clock/touch telemetry and permission-gated microphone/motion signals. It reports heuristic repetition/adaptive-proportion alarms, routes audit digests through 32 SHA-256 diagnostic lanes, serializes audit-chain writes, verifies previous-hash linkage, computes RFC 6962-style SHA-256 Merkle roots for exact 64-event batches, verifies those roots, and exports evidence JSON. The 32 lanes are not Fortuna pools, and the panel does not generate cryptographic output from sensor data. It explicitly reports zero sensor entropy credit, no SHA-3/SHAKE implementation, and no six-estimator SP 800-90B assessment.

## Expanded runtime capability matrix

The original 15 runtime checks remain and 15 additional browser capabilities are now probed, for 30 total: SharedArrayBuffer/Atomics, OffscreenCanvas readback, gzip compression round-trip, TransformStream, MessageChannel, OPFS write/read/delete, storage quota, persisted-storage status, WebCodecs audio/video configuration, WebNN, WebTransport, scheduler.postTask, transferable worker buffers, and WebRTC API presence. These are live browser capability checks or small local smoke tests, not 15 newly deployed independent subsystems. Unsupported APIs are reported as unavailable rather than simulated.

The Chromium smoke test now additionally exercises the fingerprint-only seed display, HARVESTER audit sealing and verification, and completion of the 30-entry capability probe run. The CI workflow syntax-checks the new active HTML modules. Browser E2E and CI results are recorded by the workflow run associated with the PR head; no target-device claim is inferred from headless Chromium.


## Unified STOCHASTICA Ω v8.1 convergence artifact

The uploaded `stochastica-v7.html` is preserved as the source of the unified application at `stochastica/legacy/stochastica-omega-v8.1-unified.html`. The existing operator shell adds a dedicated, lazy-loaded `Unified Ω v8.1` view (the unified engine does not start in the background while another shell view is active); the current v7-safe convergence/autonomous forks, standalone HARVESTER, secure RNG lab, platform matrix, shared runtime contract and their routes are retained unchanged.

The unified application preserves its original Reservoir, Bank, Link, Autonomy, Evidence, Memory, Harvest, Crypto, Lab and Test subsystems, and adds a Qualification tab. The duplicate `bMC` identifier was resolved by giving the live metric its own `bMCLive` ID. The qualification UI exercises the nine existing entropy diagnostics, navigation controls, SHA3-256 known-answer tests, AES-256-CTR NIST block test, ECDSA P-256 sign/verify and tamper rejection, ledger/Merkle verification, bounded source diagnostics export, offline evidence-bundle verification, and an interruptible 30-second software-load probe.

The existing Fortuna implementation and its SHA-256 conditioning path are deliberately retained as the sole cryptographic output generator. The legacy Cockpit pool remains for health, escrow and policy checks; its bytes are never used as key material. User-facing source and pool figures are labelled provisional. SHA3-256 is an independently tested auxiliary digest and release-manifest integrity hash; it is not presented as a second Fortuna engine. The raw sensor/timing streams remain provisional diagnostics and are not independently validated entropy. The old key-display handler was removed: the active vault uses OS-CSPRNG-authoritative hybrid key release, optionally mixes uncredited Fortuna output, downloads binary material, shows only a SHA-256 fingerprint, and zeroizes working buffers. Pure sensor-harvest key release is disabled. OTP uses OS-CSPRNG rejection sampling.

The qualification manifest explicitly records physical-device validation, independent entropy assessment, external cryptographic audit and thermal/power soak testing as not performed. A browser software test or passing primitive KAT does not certify SP 800-90B, FIPS, physical entropy or production readiness. The new Chromium smoke coverage opens the unified view and verifies its 12-tab qualification panel; the target Redmi Note 12 5G still requires separate physical sensor, thermal, power and permission testing.

## STOCHASTICA Ω v8.2 runtime, mesh and temporal additions

The v8.2 engineering branch adds a server-side `StochasticaRuntime` supervisor. It starts with the AETHER control-plane process, before a browser session is opened, and maintains a 10 Hz monotonic-clock heartbeat and continuously updates an online RLS AR(1) predictor from measured scheduler intervals before any UI opens. The read-only `/stochastica/runtime-status` endpoint reports uptime, tick count, heartbeat age, interval statistics and wall/monotonic offset. Container restart policy remains `unless-stopped`. This is process uptime and scheduler telemetry, not a hard real-time guarantee.

The operator shell exposes the supervisor status and lazy-loads two dedicated pages:

- `mesh.html`: actual AudioContext speaker output and AudioWorklet 512-sample correlator loaded from `mesh-worklet.js`, with AnalyserNode fallback, with audible 8-FSK, restored 17–20.5 kHz near-ultrasonic 8-FSK and a 20.5–21.76 kHz extension, packet CRC-16, opt-in 20-second auto-beacon, explicit user activation and microphone permission. A loopback check requires a real speaker-to-microphone acoustic path. Devices may filter the upper band; no ultrasonic range or link budget is guaranteed.
- `temporal.html`: live browser monotonic/wall-clock measurements, scheduler interval statistics, Allan-deviation estimates, online recursive-least-squares prediction and a feature stream from the Harvester.

The Harvester now includes clock, touch, microphone RMS, near-ultrasonic microphone-band energy, motion, camera optical-luminance and magnetometer channels where the platform exposes them, plus read-only Linux host thermal, CPU-frequency, battery voltage/current/capacity and signed battery-power/energy-integral telemetry when sysfs exposes those sensors. The energy integral is battery-only, sampled at 1 Hz, and is not a whole-device power measurement. Host sysfs readings describe the AETHER Linux host/container view, not the user's handset. Browser camera, microphone, motion and magnetometer readings come from the client device only after user permission; browser APIs do not expose handset battery voltage/current or dependable thermal sensors. It publishes only quantized feature values to the same-origin temporal computation channel; camera frames and raw microphone buffers are not forwarded. Sensor-derived cryptographic entropy credit remains exactly zero. WebCrypto OS CSPRNG remains the cryptographic randomness source.

Browser permissions are intentionally not requested during background startup. Microphone, camera, motion and magnetometer acquisition requires explicit user action and platform support. Browsers may throttle background tabs, and a browser worker cannot guarantee persistence after all clients close. The server supervisor is the pre-UI keep-alive process; it is not a replacement for hardware sensor acquisition or a real-time OS scheduler.

Verification gates still required: physical acoustic and ultrasonic response testing on target devices, real sensor permission testing, sustained-load thermal/power testing, independent entropy-source assessment and external cryptographic review. No SP 800-90B or FIPS certification is claimed.


The Harvester also calculates per-source 512-sample-window diagnostics from acquired data: most-common-value min-entropy, collision entropy, 2-tuple maximum-probability estimate, first-order Markov conditional min-entropy, longest repeat run and DEFLATE compression ratio when the browser supports CompressionStream. These are diagnostic statistics only; they are not represented as the NIST SP 800-90B validated estimator suite and never increase cryptographic entropy credit.
