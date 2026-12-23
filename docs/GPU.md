# GPUs

A GPU can be used in three ways. Each is separate, and nothing takes a GPU from the host by itself.

| Use | How | Checked |
|---|---|---|
| Run a language model | [AI engine](AI-ENGINE.md) with CUDA, ROCm or Vulkan | Vulkan ran in CI on a software driver; no physical GPU yet |
| Draw a guest's screen | Set `gpu` to `virtio`, or `gl` to render on the host's GPU | `virtio` tested; `gl` needs hardware |
| Give a guest the whole GPU, or a slice | [`sudo aether host`](VIRTUAL-MACHINE.md#give-a-guest-a-real-device) with VFIO, SR-IOV or MIG | Needs hardware |

The older JetStream worker for ONNX models runs on the CPU only. `/api/bus/gpu` is a deprecated alias that sends work to it; use `/api/bus/cpu`.
