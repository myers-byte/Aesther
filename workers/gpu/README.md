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

This is a basic inference worker, not a high-performance multi-tenant scheduler.
GPU device access, CUDA/ROCm driver compatibility, isolation and throughput
must be validated on the target host. Vulkan provider availability is not
assumed.
