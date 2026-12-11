# CPU worker

Run with `docker compose --profile workers up -d --build`. Tasks are pulled
from JetStream subject `aether.cpu.tasks` and results are published to
`aether.cpu.results`. Supported bounded operations are SHA-256 and integer
summation. No shell commands, filesystem writes or privileged operations are
available.

The v2 durable consumer uses explicit acknowledgements, a configurable
`AETHER_MAX_DELIVERIES` ceiling (1–10, default 5), exponential NAK backoff
capped at 60 seconds, and a separate `AETHER_CPU_DLQ` stream at
`aether.cpu.deadletter`. Invalid task payloads fail immediately; transient
worker exceptions are retried and then dead-lettered. Results are published
before acknowledgement so a failed result publish leaves the task eligible
for redelivery.
