# Agent orchestration
The current baseline is a SQLite-backed allowlisted job queue, read-only workers, policy evaluation and a deterministic observe/propose/simulate meta-agent. Arbitrary shell tools, general-purpose autonomous agents and privileged actions are intentionally not exposed.

The Control Center publishes allowlisted tasks to the AETHER_AGENT JetStream stream and reads persisted result/approval messages. Only host_status, memory_snapshot and sha256_text are currently allowed; privileged tools remain approval-gated and are not executed.


The agent worker uses a versioned durable JetStream consumer with explicit acknowledgements, a configurable bounded delivery ceiling, exponential retry delay and a separate `AETHER_AGENT_DLQ` dead-letter stream. Invalid requests are rejected immediately; unexpected transient execution failures are retried before being dead-lettered. Results and approval notices are published before acknowledging the task.
