# GPU / ONNX worker

The optional worker consumes JetStream subject `aether.gpu.tasks` and publishes
to `aether.gpu.results`. It supports an ONNX Runtime provider selection order
for CUDA, ROCm, Vulkan (only if a matching provider is present), OpenVINO and
CPU. The default image includes CPU ONNX Runtime only; GPU execution requires
a vendor-compatible runtime image and device access configured by the host
operator. If the requested provider is unavailable, it falls back to CPU.

Model files are read-only from `./ai/models` and must be supplied by the
operator. The worker accepts bounded ONNX inference inputs and a capability
probe; it does not download models. Docker Compose profile:
`docker compose --profile workers-gpu up -d --build`.

The v2 durable consumer uses explicit acknowledgements, a configurable
`AETHER_MAX_DELIVERIES` ceiling (1–10, default 5), exponential NAK backoff
capped at 60 seconds, and a separate `AETHER_GPU_DLQ` stream at
`aether.gpu.deadletter`. Validation and missing-model failures are terminal;
transient runtime/provider exceptions are retried and then dead-lettered.
Results are published before acknowledgement. This is not a high-performance
multi-tenant scheduler: GPU access, drivers, isolation and throughput remain
hardware-gated.
