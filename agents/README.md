# Agent orchestration
The current baseline is a SQLite-backed allowlisted job queue, read-only workers, policy evaluation and a deterministic observe/propose/simulate meta-agent. Arbitrary shell tools, general-purpose autonomous agents and privileged actions are intentionally not exposed.

The Control Center publishes allowlisted tasks to the AETHER_AGENT JetStream stream and reads persisted result/approval messages. Only host_status, memory_snapshot and sha256_text are currently allowed; privileged tools remain approval-gated and are not executed.
