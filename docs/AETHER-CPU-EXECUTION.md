# AETHER CPU execution integration

## Execution contract

AETHER cognition and tensor workloads use the existing Aesther CPU worker lane.
The execution stack is:

1. Control plane validates a bounded task and publishes it to
   `aether.cpu.tasks` in the `AETHER_CPU` JetStream stream.
2. The unprivileged CPU worker receives one task at a time.
3. ONNX inference constructs a session with
   `providers=["CPUExecutionProvider"]`; no accelerator auto-detection or
   provider fallback is permitted.
4. Model files are resolved beneath `/models`, mounted read-only from
   `ai/models`; absolute paths, traversal and symlink escapes are rejected.
5. Input and output tensor sizes, numeric range, shape and CPU thread count are
   bounded. The worker has a container CPU/memory/PID limit and no Linux
   capabilities.
6. Results are published to `aether.cpu.results`.

## Isolation and compatibility

- No changes are made to QEMU, KVM/TCG selection, guest boot arguments, disk
  formats, VM lifecycle APIs, host GPU drivers, VFIO bindings, or host cgroups.
- The former GPU worker, CUDA image and NVIDIA Compose overlay are removed.
- `/api/bus/gpu` remains as a temporary deprecated alias and forwards only to
  the CPU lane. It does not publish to a GPU stream or invoke a GPU runtime.
- New clients must use `/api/bus/cpu`.
- The CPU worker is opt-in through the existing `workers` Compose profile.
  The base control center remains unchanged unless that profile is started.

## Verification gates

- Unit tests prove task validation, traversal/symlink rejection, shape bounds,
  and that the ONNX session is constructed with the CPU provider only.
- Repository CI must pass before merge.
- A real ONNX round-trip requires an approved model file in `ai/models` and a
  running NATS JetStream plus CPU worker. No model is fabricated or bundled.
- QEMU VM tests remain separate because model execution provider selection does
  not change QEMU hardware acceleration.
