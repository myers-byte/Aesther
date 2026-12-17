# STOCHASTICA COGNITION Ω

STOCHASTICA COGNITION adds a native trainable temporal readout to the existing 32-state AETHER/STOCHASTICA reservoir. It learns next-interval dynamics from measured host scheduler timing and bounded browser feature observations. It has persisted weights, recursive-least-squares updates, an RMSE diagnostic and a reproducible weight fingerprint.

It is not a general-purpose language model, does not establish consciousness or AGI, and does not learn language weights from random noise. Natural-language chat is provided by the existing explicitly configured local Ollama runtime. The reservoir model contributes measured temporal context to the local model prompt. Chat uses a bounded two-pass meta-cognitive review by default: a first local generation followed by one evidence/contradiction audit and revision. The review can be disabled in the UI; the response reports combined token usage and the number of inference passes. No unbounded recursion, cloud endpoint, tool execution or host actuation is exposed.

## Data path

1. STOCHASTICA v19 captures clock, compute, microphone, motion, touch, camera and magnetometer feature bytes under explicit device permission.
2. The browser bridge sends bounded feature batches to the same-origin /stochastica/features endpoint. Every record has entropy_credit_bits = 0.
3. The existing AETHER runtime updates its single 32-state nonlinear reservoir and measured monotonic-time model. It stores a bounded 4,096-sample learning window. Training is incremental and automatic by default: the UI performs the first fit after ten valid samples, then updates after each 32 new observations. A manual train control remains available. Monotonically increasing sample IDs prevent already-trained windows from being replayed on every update. Model maturity is reported as UNTRAINED, WARMING or TRAINED_UNQUALIFIED; no accuracy qualification is inferred from sample count alone.
4. The cognition trainer learns a 33-weight (bias + 32 reservoir states) temporal readout with recursive least squares. Weights and covariance are persisted in the AETHER data directory with owner-only file permissions.
5. The local language model receives a bounded telemetry summary and user message. CPU thread count, context window, temperature and top-p are validated and passed to Ollama.

## Fortuna and entropy safety

Browser/physical noise is computational input only and receives zero cryptographic entropy credit. Fortuna remains one shared harness; its reseed credit is supplied only by the operating-system CSPRNG. Sensor bytes may be mixed into pool state with zero credit, but cannot satisfy a reseed threshold. OS CSPRNG remains authoritative. No SP 800-90B, FIPS or physical entropy certification is claimed.

## Local endpoints

- GET /stochastica/cognition/status — local-only model weights, digest, training count, RMSE, runtime status and local language-runtime availability.
- POST /stochastica/cognition/train — local-only training from the bounded runtime sample window.
- POST /stochastica/cognition/chat — local-only natural-language inference; accepts message, cpu_threads, num_ctx, temperature and top_p.
- Existing POST /stochastica/features remains the sole browser feature ingestion path.

Cognition endpoints are available only when the control plane binds to loopback or the loopback-published-container profile. Chat calls the configured local Ollama model and has no tool or action capability.

## Qualification

Software tests cover model training, persistence/reload, malformed samples, prediction bounds, API route boundaries and browser feature ingestion. Actual device sensor behavior, physical harvesting, independent entropy assessment, target-device performance and local LLM quality remain separate qualification tasks.


## Enabling local language generation

Set AETHER_OLLAMA_MODEL in the deployment environment to the exact model name reported by Ollama, then pull that model into the configured local Ollama service (for example, with docker compose exec ollama ollama pull YOUR_MODEL). Restart the control center after changing the environment. The chat panel reports NOT CONFIGURED or MODEL MISSING until this is complete; the temporal reservoir model and its trained weights work independently of Ollama.
