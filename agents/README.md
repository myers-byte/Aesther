# Agent orchestration

Build/run with `docker compose --profile agents up -d --build`. The service
consumes JSON tasks from JetStream subject `aether.agent.tasks`, publishes
results to `aether.agent.results`, and sends privileged requests to
`aether.agent.approvals`.

The default policy permits only host-status, memory-snapshot and bounded
SHA-256 tools. Unknown tools are denied. Privileged tool names are routed to
an approval-required event and are **never executed**. Shell execution is
disabled. The container runs non-root, read-only, without Linux capabilities.
This is a deterministic tool orchestrator, not an LLM reasoning engine or a
general-purpose MCP server. NATS is exposed on loopback only by Compose.
