# STOCHASTICA COGNITION Ω

## 1. Purpose and position in AestherOS

**STOCHASTICA COGNITION Ω** is the trainable temporal-intelligence layer introduced by the STOCHASTICA Ω v19 integration. It adds a native, persistent learning readout to AETHER's existing 32-dimensional nonlinear reservoir. Its narrow, testable task is to learn short-horizon runtime dynamics—principally the next measured host-runtime interval—from recent reservoir states.

The subsystem has two deliberately separate parts:

1. **Native temporal cognition:** a deterministic 32-state reservoir, a 33-parameter linear readout, and incremental recursive least-squares (RLS) learning. This path is implemented in AestherOS and can train without a language model.
2. **Local natural-language interface:** an optional, explicitly configured Ollama model. It turns the bounded telemetry/model context and the operator's prompt into a readable explanation. It is not the temporal readout and is not fine-tuned by reservoir samples.

This is a bounded adaptive computation component—not a claim of consciousness, general intelligence, AGI, autonomous agency, or a new foundation model. It has no cloud inference dependency, arbitrary tool execution, or host-actuation permission.

## 2. Implementation map

| Path | Responsibility |
|---|---|
| `src/aether/stochastica_runtime.py` | Host metrology, feature ingestion, deterministic reservoir updates, bounded learning-sample history and runtime status |
| `src/aether/stochastica_cognition.py` | 32-state readout, RLS training, prediction, status metrics, weight fingerprint and persistence |
| `src/aether/api.py` | Local-only status, training and chat endpoints; feature-ingestion boundary |
| `stochastica/engineering.html` | v19 engineering workspace, Cognition AI panel, training controls, live metrics and local chat |
| `docs/STOCHASTICA-INTEGRATION.md` | Broader STOCHASTICA workspace, browser runtime, harvester and integration boundaries |
| `tests/test_stochastica_cognition.py` | Training, incremental updates, persistence, replay rejection, malformed-input and API-contract tests |
| `tests/browser/stochastica-runtime-smoke.mjs` | Browser-level STOCHASTICA workspace and runtime smoke coverage |

The Cognition AI panel is exposed as a dedicated tab in the integrated v19 engineering workspace. It is not a separate competing reservoir or a duplicate entropy engine.

## 3. Architecture and computation

### 3.1 Runtime measurement

The host runtime samples on a background thread. The default period is **0.1 seconds (10 Hz)**; the runtime accepts configured periods from 0.02 to 1.0 seconds. It uses a monotonic clock to measure actual elapsed intervals rather than assuming that the requested sleep period was achieved exactly.

On Linux, host observations are read from sysfs where available:

- thermal-zone temperatures;
- per-CPU scaling frequencies;
- battery voltage, current, capacity and power;
- remaining battery energy, when exposed.

Missing hardware readings remain empty or null; they are not fabricated. The runtime records its measured interval and constructs a bounded feature vector. The current vector contains seven normalized values: elapsed interval, mean thermal reading, mean CPU frequency, battery voltage, absolute battery current, battery capacity and absolute battery power. Values are clamped to their documented normalized ranges before entering the reservoir.

The battery energy field is explicitly the remaining stored battery energy. It is not a signed energy-flow measurement and is not evidence of harvested energy.

### 3.2 The 32-state reservoir

The runtime maintains one 32-element state vector. Each update applies a deterministic nonlinear recurrence using the current feature, two fixed recurrent taps from the previous state, a deterministic per-state bias and a hyperbolic-tangent activation:

`x_i(t+1) = tanh(0.62 r_i(t) + 0.21 c_i(t) + 0.85(u_i(t)-0.5) + b_i)`

Here, `r_i` and `c_i` are fixed indexed recurrent state taps, `u_i` is the selected normalized feature, and `b_i` is the deterministic state bias. The implementation is a fixed, reproducible reservoir recurrence; the learned parameters are in the readout, not in a trained recurrent matrix.

The host loop and accepted browser feature events update this same runtime reservoir. The bounded browser feature bridge supports clock, touch, microphone, ultrasound, motion, camera and magnetometer observations, along with defined host/compute context source labels. Actual availability depends on the browser, device, permission and deployment context. The feature-ingestion API validates the schema, source, byte range, timestamp, session and per-source sequence order. Replayed or out-of-order events are rejected.

### 3.3 Learning target and sample history

The runtime retains at most **4,096** recent learning samples. Each valid sample contains:

- a monotonically increasing sample identifier;
- its observation time;
- a copy of the 32-state reservoir vector;
- a normalized temporal target derived from the measured runtime interval.

The temporal target is the measured interval expressed in seconds and bounded to the range 0–1. The cognition readout therefore predicts a bounded next-interval quantity; it does not infer arbitrary operating-system commands or learn an unrestricted world model.

The browser/physical feature path can contribute computational observations to the reservoir and learning window. Those observations are not cryptographic entropy.

## 4. Trainable temporal readout

### 4.1 Parameter count

The readout input is the 32-state reservoir vector augmented with a constant bias feature:

- 32 reservoir-state inputs;
- 1 bias input;
- **33 trainable weights** total.

The implementation identifies the model as `STOCHASTICA-ESN-32`. Its RLS covariance matrix is 33 × 33. Initial covariance is diagonal with 1,000 on each diagonal entry. The RLS forgetting factor is **0.995**, allowing new observations to influence the estimate while retaining historical information.

### 4.2 Incremental RLS update

For each valid temporal training pair, the trainer:

1. constructs the 33-element readout vector;
2. computes the covariance-projected input and RLS denominator;
3. calculates the gain vector;
4. computes the current prediction and pre-update residual;
5. updates the 33 weights;
6. updates the covariance matrix using the forgetting factor.

This is an online parameter update. It is not back-propagation through the reservoir, a transformer optimizer, or language-model fine-tuning.

### 4.3 Initial fit, subsequent updates and replay protection

The initial fit requires at least **10 valid measured samples**. The engineering UI enables incremental automatic training by default: it initiates the first fit after the initial threshold and then requests updates after **32 new observations**. A manual Train / update weights control is also available.

The trainer sorts valid samples by sample ID and processes only observations newer than the model's last consumed ID. Where an earlier sample is available, it can form the boundary pair between the last previously consumed state and the first new target. This permits incremental continuity without reprocessing the old window. A repeated training request with no new sample IDs is rejected.

The `training_samples` statistic counts successfully processed temporal training pairs, not raw sensor events and not necessarily the number of samples currently held in the 4,096-entry buffer. For example, the unit test's initial 80 observations produce 79 adjacent temporal pairs. The replay test then adds five new observations and verifies that the cumulative trained-pair count becomes 84.

## 5. Metrics and what they mean

The local cognition status response exposes the following model metrics:

| Metric | Meaning |
|---|---|
| `state_size` | Reservoir dimension; currently 32 |
| `weights` | Current 33 readout parameters; returned only through the local-only status route |
| `weights_sha256` | SHA-256 fingerprint of the serialized current weight vector; useful for identifying a model state, not proof of correctness |
| `weight_norm` | Euclidean norm of the 33 readout weights |
| `training_samples` | Number of successfully processed temporal training pairs |
| `last_sample_id` | Highest sample ID consumed by the trainer; supports replay protection |
| `rmse` | Root mean square of the residuals measured during the most recent training update |
| `predicted_interval_ms` | Latest readout prediction converted to milliseconds and bounded to 0–1,000 ms |
| `cpu_count` | Host logical CPU count reported to the operator interface |
| `sensor_entropy_credit_bits` | Always 0 for browser/physical feature observations |
| `qualification_state` | Model lifecycle label: UNTRAINED, WARMING or TRAINED_UNQUALIFIED |

### 5.1 Qualification labels

- **UNTRAINED:** no temporal training pairs have been learned.
- **WARMING:** at least one pair has been learned, but fewer than 100 pairs have been accumulated.
- **TRAINED_UNQUALIFIED:** at least 100 pairs have been accumulated.

These are maturity labels only. The 100-pair threshold is not an accuracy threshold, statistical confidence interval, benchmark pass, or deployment qualification. Even `TRAINED_UNQUALIFIED` explicitly means the model has not been accuracy-qualified.

### 5.2 RMSE interpretation

The reported RMSE is calculated from the residuals observed during the latest RLS update. It is a useful online diagnostic for whether the readout is tracking its training sequence. It is **not** a held-out validation score, cross-validation result, generalization guarantee, or evidence that the model is accurate on another host or workload. Compare it across controlled runs with the same target definition and measurement conditions.

### 5.3 Prediction interpretation

The readout computes a scalar from the 33-element input vector, converts it to milliseconds and clamps the result to 0–1,000 ms. It is a bounded temporal estimate. It must not be interpreted as a scheduler guarantee, hard real-time deadline, CPU-frequency command, or autonomous control instruction.

## 6. Persistence and integrity

The model persists the weights, covariance matrix, training-pair count, last consumed sample ID, RMSE, schema identifier, algorithm description, learning protocol and qualification label in the AETHER data directory.

The file schema is `stochastica.cognition.weights.v1`. Writes use a temporary file, flush and fsync before atomic replacement. File creation requests mode **0600**, and the implementation reapplies owner-only permissions after replacement. Loading validates the schema, dimensions and finite numeric values before accepting the stored weights and covariance. Invalid or malformed persisted data is ignored rather than loaded into the live model.

The SHA-256 weight fingerprint identifies the current serialized weight vector. It is not a digital signature, remote attestation, proof of trusted execution, or substitute for access control.

## 7. Natural-language interface and bounded meta-cognition

The Cognition AI panel can send an operator question to the configured local Ollama runtime. The temporal model contributes a bounded telemetry summary; the Ollama model performs natural-language generation. These are separate computations:

- the 32-state readout learns a numeric temporal relationship;
- Ollama generates language using its own pre-existing model weights;
- reservoir training does not fine-tune Ollama;
- Ollama is optional and the temporal readout can train without it.

The chat request supports bounded controls for CPU thread count, context window, temperature and top-p. Values are validated before being passed to the local runtime. Conversation history is bounded.

An optional meta-cognitive review uses at most two inference passes: an initial local response, followed by one evidence/contradiction review and revision. The review can be disabled in the UI. The response reports the inference-pass and combined token-usage information where returned by the runtime. This is a finite review step, not an unbounded recursive self-improvement loop.

If `AETHER_OLLAMA_MODEL` is not configured, or the configured model is not present in the local Ollama service, language generation is unavailable and the UI reports the corresponding configuration/model status. This does not disable the native temporal readout or its persisted weights.

## 8. API contract and security boundary

The cognition API is intentionally local-only. It is available when the control plane binds to loopback or when the explicitly configured loopback-published-container profile is used. It is not a public remote inference API.

| Method and route | Purpose |
|---|---|
| `GET /stochastica/cognition/status` | Returns model metrics and weights, runtime state, available training samples, new-sample count and local language-runtime availability |
| `POST /stochastica/cognition/train` | Trains or incrementally updates the readout from the bounded runtime learning window |
| `POST /stochastica/cognition/chat` | Sends a bounded operator prompt and optional bounded history to the configured local Ollama model |
| `POST /stochastica/features` | Sole browser feature-ingestion route used to feed accepted feature batches into the runtime |

The feature-ingestion route enforces its schema, approved source names, positive sequence numbers, byte-valued features, finite and recent timestamps, and an explicit `entropy_credit_bits = 0` assertion. Same-origin checks and the local-only cognition gate constrain the browser/control-plane boundary. The chat endpoint has no exposed tool execution or host-action capability.

Do not publish the cognition status route to an untrusted network: it includes internal model state and operational telemetry. Keep the operator token and local service configuration out of source control.

## 9. Fortuna, sensors and cryptographic entropy

The cognition system must not be confused with an entropy certification system.

- Browser, microphone, motion, camera, magnetometer, timing and other physical/environmental observations are computational features.
- Their cryptographic entropy credit is **zero**.
- Fortuna remains a single shared cryptographic harness; reseed credit comes only from the operating-system CSPRNG.
- Sensor bytes may be mixed as zero-credit context but cannot satisfy a Fortuna reseed threshold.
- The OS CSPRNG remains authoritative for cryptographic randomness.

No NIST SP 800-90B validation, FIPS validation, physical entropy certification, or claim of entropy-positive computation is made by this layer. Statistical health displays and diagnostic tests do not change that boundary.

## 10. Operator workflow

1. Start AestherOS and its Control Center using the repository's normal operations instructions.
2. Open the STOCHASTICA workspace and select **Cognition AI**.
3. Confirm that the local cognition service is online. Refresh model status to inspect the current lifecycle label, training-pair count, RMSE, weight norm, prediction and fingerprint.
4. Allow the host runtime to collect measured samples. If browser feature collection is used, grant only the permissions needed for the selected sources.
5. Leave incremental auto-training enabled for normal operation, or use **Train / update weights** after sufficient new samples have arrived.
6. Confirm that the training-pair count advances and that the last sample ID changes. A request with no new samples should be rejected rather than silently replaying old data.
7. Configure and start the local Ollama service and set `AETHER_OLLAMA_MODEL` to an exact installed model name if natural-language chat is required. Refresh status and confirm that the model is available.
8. Ask bounded questions about the current measurements or temporal behavior. Adjust CPU threads, context, temperature and top-p within the UI's validated ranges. Enable or disable the bounded two-pass review according to the task.
9. Treat RMSE as a training diagnostic and the maturity label as a lifecycle state—not as proof of predictive quality or production readiness.

## 11. Verification coverage and remaining qualification

The cognition unit tests cover:

- initial temporal training and incremental weight updates;
- 33-weight shape and 64-character SHA-256 fingerprint;
- persistence, reload and owner-only file permissions;
- duplicate-sample/replay rejection;
- insufficient and malformed training data;
- bounded prediction output and zero sensor entropy credit;
- API route presence, local-only gating and Ollama CPU/context controls;
- the explicitly bounded two-pass meta-cognitive review.

The browser runtime smoke coverage exercises the integrated STOCHASTICA workspace, safe Harvester diagnostics, audit/Merkle behavior, same-origin feature ingestion, reservoir delivery, zero entropy credit and the browser capability matrix. This is distinct from proving the model's predictive quality on real workloads.

The following remain separate qualification activities and must not be inferred from unit tests or a successful browser smoke test:

- measured accuracy on held-out, representative host workloads;
- calibration and drift evaluation across different machines and thermal/power states;
- long-duration stability and performance overhead measurement;
- actual microphone, motion, camera and magnetometer operation on target devices;
- local Ollama model quality, latency and resource consumption for the selected model;
- independent security review and any formal certification.

## 12. Design boundaries

STOCHASTICA COGNITION Ω is deliberately narrow, measurable and bounded. It adds online temporal learning to the AETHER runtime without merging separate legacy reservoirs, treating sensor noise as cryptographic entropy, granting an AI model host privileges, or implying that a local language model has been retrained. Its value should be assessed through reproducible measurements, model fingerprints, replay-safe incremental updates and held-out evaluation—not through sample count or anthropomorphic claims.

## References

- [STOCHASTICA integration architecture](STOCHASTICA-INTEGRATION.md)
- [AestherOS operations manual](OPERATIONS-MANUAL.md)
- [System integration and acceptance matrix](INTEGRATION-MATRIX.md)
