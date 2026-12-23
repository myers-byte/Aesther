# CPU worker

Run it with `make compose-workers`. Tasks are pulled from `aether.cpu.tasks` and results are published to `aether.cpu.results`.

Supported operations are SHA-256, integer summation, a capability probe and ONNX inference through `CPUExecutionProvider`. Models are read from `/models`, mounted read-only from `ai/models`. The worker runs no shell commands or privileged operations. Failed tasks are retried with bounded backoff, then moved to a persisted dead-letter stream.
