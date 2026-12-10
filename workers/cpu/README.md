# CPU worker

Run with `docker compose --profile workers up -d --build`. Tasks are pulled
from JetStream subject `aether.cpu.tasks` and results are published to
`aether.cpu.results`. Supported bounded operations are SHA-256 and integer
summation. No shell commands, filesystem writes or privileged operations are
available. Queue retry/dead-letter policy and cgroup pinning are not yet wired.
