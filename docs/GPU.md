# GPU hardware boundary

AETHER model and tensor inference is CPU-only. The JetStream inference worker
uses ONNX Runtime with the provider list fixed to
`["CPUExecutionProvider"]`; it does not select, probe, or dispatch CUDA,
ROCm, Vulkan, OpenVINO, or other GPU execution providers.

GPU references elsewhere in the VM project concern host capability observation,
gaming preflight, or explicitly operator-managed VFIO passthrough. They are not
model execution paths. No host GPU device is detached, rebound, or assigned by
the CPU inference integration.

The former GPU worker and NVIDIA Compose overlay have been retired. The
`/api/bus/gpu` endpoint remains temporarily as a deprecated compatibility
alias and forwards accepted tasks to the CPU stream only. New clients must use
`/api/bus/cpu`. Remove the legacy alias only in a separately versioned API
change after clients have migrated.
