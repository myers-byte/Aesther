# Workers

`src/aether/workers.py` is the in-process pool. It runs the bounded, read-only job kinds: host snapshot, VM preflight, capacity estimate, gaming preflight and meta observation.

`workers/cpu` is the optional JetStream worker. `workers/jetstream_runtime.py` holds the acknowledgement, retry and dead-letter handling it shares with the agent orchestrator. There is no GPU worker; see [GPU boundary](../docs/GPU.md).
