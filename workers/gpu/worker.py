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


def _max_deliveries():
    try:
        value = int(os.getenv("AETHER_MAX_DELIVERIES", "5"))
    except (TypeError, ValueError):
        value = 5
    return max(1, min(value, 10))


MAX_DELIVERIES = _max_deliveries()


def retry_delay(delivery_count):
    """Exponential retry delay, capped at one minute."""
    return min(2 ** max(0, int(delivery_count) - 1), 60)


def is_permanent_error(error):
    return isinstance(error, (ValueError, TypeError, UnicodeDecodeError, FileNotFoundError))


async def run():
    from nats.aio.client import Client as NATS
    from nats.js.api import AckPolicy, ConsumerConfig

    nc = NATS()
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"))
    js = nc.jetstream()
    try:
        await js.stream_info("AETHER_GPU")
    except Exception:
        await js.add_stream(name="AETHER_GPU", subjects=["aether.gpu.tasks", "aether.gpu.results"])
    try:
        await js.stream_info("AETHER_GPU_DLQ")
    except Exception:
        await js.add_stream(name="AETHER_GPU_DLQ", subjects=["aether.gpu.deadletter"])

    # A versioned durable ensures existing v1 consumers with implicit ack
    # settings cannot silently bypass bounded delivery/retry policy.
    consumer = ConsumerConfig(
        durable_name="aether-gpu-v2",
        ack_policy=AckPolicy.EXPLICIT,
        ack_wait=300,
        max_deliver=MAX_DELIVERIES,
        max_ack_pending=1,
    )
    sub = await js.pull_subscribe("aether.gpu.tasks", durable="aether-gpu-v2", config=consumer)
    print("AETHER GPU/ONNX worker ready", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                payload = None
                try:
                    if len(msg.data) > 131072:
                        raise ValueError("message too large")
                    payload = json.loads(msg.data)
                    result = handle(payload)
                except Exception as error:
                    task_id = str(payload.get("id", ""))[:128] if isinstance(payload, dict) else ""
                    failure = {"id": task_id, "status": "failed", "error": str(error)[:256]}
                    if is_permanent_error(error):
                        await js.publish("aether.gpu.results", json.dumps(failure, sort_keys=True).encode())
                        await msg.ack()
                        continue
                    try:
                        deliveries = int(msg.metadata.num_delivered)
                    except Exception:
                        deliveries = 1
                    if deliveries < MAX_DELIVERIES:
                        await msg.nak(delay=retry_delay(deliveries))
                        continue
                    dead_letter = {
                        "id": task_id,
                        "status": "dead_lettered",
                        "delivery_count": deliveries,
                        "error": str(error)[:256],
                        "payload": payload if isinstance(payload, dict) else None,
                    }
                    await js.publish("aether.gpu.deadletter", json.dumps(dead_letter, sort_keys=True).encode())
                    await js.publish("aether.gpu.results", json.dumps(failure, sort_keys=True).encode())
                    await msg.ack()
                    continue
                await js.publish("aether.gpu.results", json.dumps(result, sort_keys=True).encode())
                await msg.ack()
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
