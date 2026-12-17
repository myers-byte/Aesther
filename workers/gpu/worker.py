"""ONNX Runtime worker with explicit provider detection and CPU fallback."""
import asyncio
import json
import os
from pathlib import Path

MODEL_ROOT = Path(os.getenv("AETHER_MODEL_ROOT", "/models")).resolve()
PREFERENCE = {
    "cuda": ["TensorrtExecutionProvider", "CUDAExecutionProvider"],
    "rocm": ["ROCMExecutionProvider"],
    "vulkan": ["VulkanExecutionProvider"],
    "openvino": ["OpenVINOExecutionProvider"],
    "cpu": ["CPUExecutionProvider"],
    "auto": ["TensorrtExecutionProvider", "CUDAExecutionProvider",
             "ROCMExecutionProvider", "OpenVINOExecutionProvider",
             "VulkanExecutionProvider", "CPUExecutionProvider"],
}


def nats_auth_options():
    token = os.getenv("NATS_TOKEN")
    return {"token": token} if token else {}


def select_provider(mode, available):
    mode = mode.lower()
    if mode not in PREFERENCE:
        raise ValueError("AETHER_GPU_MODE must be auto, cuda, rocm, vulkan, openvino or cpu")
    for provider in PREFERENCE[mode]:
        if provider in available:
            return provider
    if "CPUExecutionProvider" in available:
        return "CPUExecutionProvider"
    raise RuntimeError("No compatible ONNX Runtime execution provider is installed")


def resolve_model(name):
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError("model must be a relative path under /models")
    path = (MODEL_ROOT / name).resolve()
    if MODEL_ROOT not in path.parents or path.suffix.lower() != ".onnx":
        raise ValueError("model path escapes /models or is not an ONNX file")
    if not path.is_file():
        raise FileNotFoundError("model file is not present in the offline model cache")
    return path


def capability_report(mode=None, providers=None):
    if providers is None:
        try:
            import onnxruntime as ort
            providers = ort.get_available_providers()
        except ImportError:
            providers = []
    mode = mode or os.getenv("AETHER_GPU_MODE", "auto")
    selected = select_provider(mode, providers) if providers else None
    return {"requested_mode": mode, "available_providers": list(providers),
            "selected_provider": selected,
            "cpu_fallback": selected == "CPUExecutionProvider"}


def infer(task):
    import numpy as np
    import onnxruntime as ort
    model = resolve_model(task.get("model"))
    available = ort.get_available_providers()
    provider = select_provider(os.getenv("AETHER_GPU_MODE", "auto"), available)
    session = ort.InferenceSession(str(model), providers=[provider, "CPUExecutionProvider"])
    inputs = session.get_inputs()
    values = task.get("input")
    if not isinstance(values, list) or len(values) > 100000:
        raise ValueError("input must be a bounded numeric list")
    array = np.asarray(values, dtype=np.float32)
    if array.size > 100000:
        raise ValueError("input tensor exceeds 100000 elements")
    result = session.run(None, {inputs[0].name: array})
    return {"provider": session.get_providers()[0],
            "outputs": [item.tolist() for item in result]}


def handle(task):
    if not isinstance(task, dict):
        raise ValueError("task must be an object")
    task_id = str(task.get("id", ""))[:128]
    kind = task.get("kind")
    if not task_id:
        raise ValueError("task id is required")
    if kind == "capability_probe":
        result = capability_report()
    elif kind == "onnx_inference":
        result = infer(task)
    else:
        raise ValueError("unsupported GPU worker task")
    return {"id": task_id, "status": "completed", "result": result}


async def run():
    from nats.aio.client import Client as NATS
    nc = NATS()
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"), **nats_auth_options())
    js = nc.jetstream()
    try:
        await js.stream_info("AETHER_GPU")
    except Exception:
        await js.add_stream(name="AETHER_GPU",
                            subjects=["aether.gpu.tasks", "aether.gpu.results"])
    sub = await js.pull_subscribe("aether.gpu.tasks", durable="aether-gpu-v1")
    print("AETHER GPU/ONNX worker ready", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                try:
                    if len(msg.data) > 131072:
                        raise ValueError("message too large")
                    result = handle(json.loads(msg.data))
                except Exception as error:
                    result = {"status": "failed", "error": str(error)[:256]}
                await js.publish("aether.gpu.results",
                                 json.dumps(result, sort_keys=True).encode())
                await msg.ack()
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
