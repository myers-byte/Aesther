"""Bounded CPU-only task worker for NATS JetStream; no shell or GPU execution."""

import asyncio
import hashlib
import math
import os
import ssl
from pathlib import Path

MODEL_ROOT = Path(os.getenv("AETHER_MODEL_ROOT", "/models")).resolve()
MAX_INPUT_ELEMENTS = 4096
MAX_OUTPUT_ELEMENTS = 4096
MAX_RESULT_BYTES = 16 * 1024


def nats_auth_options():
    token = os.getenv("NATS_TOKEN")
    if not token:
        raise RuntimeError("NATS_TOKEN is required for every CPU worker connection")
    return {"token": token}


def resolve_model(name):
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError("model must be a relative path under /models")
    candidate = (MODEL_ROOT / name).resolve()
    if MODEL_ROOT not in candidate.parents or candidate.suffix.lower() != ".onnx":
        raise ValueError("model path escapes /models or is not an ONNX file")
    if not candidate.is_file():
        raise FileNotFoundError("model file is not present in the offline model cache")
    return candidate


def _shape_for(model_input, values, requested_shape):
    declared = list(model_input.shape)
    if requested_shape is not None:
        if (
            not isinstance(requested_shape, list)
            or not requested_shape
            or len(requested_shape) != len(declared)
            or any(type(dim) is not int or dim < 1 for dim in requested_shape)
        ):
            raise ValueError("shape must contain one positive integer per model input dimension")
        shape = requested_shape
    elif all(type(dim) is int and dim > 0 for dim in declared):
        shape = declared
    elif len(declared) == 1:
        shape = [len(values)]
    elif len(declared) == 2 and declared[0] in (1, "N", None):
        shape = [1, len(values)]
    else:
        raise ValueError("dynamic model dimensions require an explicit input shape")
    if math.prod(shape) != len(values):
        raise ValueError("input element count does not match the requested model shape")
    for expected, actual in zip(declared, shape, strict=False):
        if type(expected) is int and expected > 0 and expected != actual:
            raise ValueError("input shape conflicts with the model's static dimensions")
    return shape


def infer_cpu(task):
    try:
        import numpy as np
        import onnxruntime as ort
    except ImportError as error:
        raise RuntimeError("CPU ONNX inference requires numpy and onnxruntime") from error

    model = resolve_model(task.get("model"))
    values = task.get("input")
    if (
        not isinstance(values, list)
        or not 1 <= len(values) <= MAX_INPUT_ELEMENTS
        or any(
            type(value) not in (int, float)
            or (isinstance(value, float) and not math.isfinite(value))
            or abs(value) > 3.4028235e38
            for value in values
        )
    ):
        raise ValueError("input must contain 1..4096 finite numeric values")
    options = ort.SessionOptions()
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = max(1, min(int(os.getenv("AETHER_CPU_INTRA_OP_THREADS", "1")), 8))
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    providers = session.get_providers()
    if providers != ["CPUExecutionProvider"]:
        raise RuntimeError("CPU-only invariant violated: runtime selected a non-CPU provider")
    inputs = session.get_inputs()
    if len(inputs) != 1 or inputs[0].type != "tensor(float)":
        raise ValueError("CPU inference currently accepts one float32 tensor input")
    shape = _shape_for(inputs[0], values, task.get("shape"))
    tensor = np.asarray(values, dtype=np.float32).reshape(shape)
    outputs = session.run(None, {inputs[0].name: tensor})
    result = []
    for output in outputs:
        array = np.asarray(output)
        if (
            array.size > MAX_OUTPUT_ELEMENTS
            or array.dtype.kind not in "fiu"
            or (array.dtype.kind == "f" and not np.isfinite(array).all())
        ):
            raise ValueError("model output is non-numeric or exceeds the output bound")
        result.append(array.tolist())
    return {
        "execution_backend": "CPUExecutionProvider",
        "device": "CPU",
        "input_shape": shape,
        "output_count": len(result),
        "outputs": result,
    }


def handle(task):
    if not isinstance(task, dict):
        raise ValueError("task must be an object")
    task_id = str(task.get("id", ""))[:128]
    kind = task.get("kind")
    if not task_id:
        raise ValueError("task id is required")
    if kind == "sha256":
        value = task.get("text", "")
        if not isinstance(value, str) or len(value) > 65536:
            raise ValueError("text must be at most 65536 characters")
        result = {"sha256": hashlib.sha256(value.encode()).hexdigest(), "execution_backend": "python-cpu"}
    elif kind == "sum_ints":
        values = task.get("values")
        if not isinstance(values, list) or len(values) > 100000:
            raise ValueError("values must be a list of at most 100000 integers")
        if any(type(value) is not int for value in values):
            raise ValueError("all values must be integers")
        result = {"sum": sum(values), "execution_backend": "python-cpu"}
    elif kind == "capability_probe":
        try:
            import numpy as np
            import onnxruntime as ort

            result = {
                "execution_backend": "CPUExecutionProvider",
                "provider_policy": "CPU-only",
                "onnxruntime_version": ort.__version__,
                "numpy_version": np.__version__,
            }
        except ImportError as error:
            raise RuntimeError("CPU ONNX runtime dependencies are unavailable") from error
    elif kind == "onnx_inference":
        result = infer_cpu(task)
    else:
        raise ValueError("unsupported CPU task")
    return {"id": task_id, "status": "completed", "result": result}


async def run():
    import sys

    try:
        from jetstream_runtime import durable_pull_subscribe, ensure_stream, process_message
    except ModuleNotFoundError:
        # Local execution uses workers/cpu as sys.path[0]; the shared runtime
        # lives one directory above it. In the container both files share /app.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from jetstream_runtime import durable_pull_subscribe, ensure_stream, process_message

    from nats.aio.client import Client as NATS

    nc = NATS()
    ca_file = os.getenv("NATS_CA_FILE")
    tls = ssl.create_default_context(cafile=ca_file) if ca_file else None
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"), tls=tls, **nats_auth_options())
    js = nc.jetstream()
    await ensure_stream(js, "AETHER_CPU", ["aether.cpu.tasks", "aether.cpu.results"])
    await ensure_stream(
        js,
        "AETHER_CPU_DLQ",
        ["aether.cpu.dead"],
        max_msgs=10000,
        max_bytes=64 * 1024 * 1024,
    )
    sub = await durable_pull_subscribe(js, "aether.cpu.tasks", "aether-cpu-v1")
    print("AETHER CPU-only worker ready; bounded retry/dead-letter policy active", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                await process_message(
                    msg,
                    js,
                    handle,
                    "cpu",
                    "aether.cpu.results",
                    "aether.cpu.dead",
                )
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
