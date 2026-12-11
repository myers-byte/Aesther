import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "workers" / "gpu" / "worker.py"
SPEC = importlib.util.spec_from_file_location("aether_gpu_worker", MODULE)
GPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GPU)


def test_auto_provider_prefers_available_accelerator():
    assert GPU.select_provider("auto", ["CPUExecutionProvider", "CUDAExecutionProvider"]) == "CUDAExecutionProvider"


def test_requested_provider_falls_back_to_cpu():
    assert GPU.select_provider("rocm", ["CPUExecutionProvider"]) == "CPUExecutionProvider"


def test_unknown_mode_is_rejected():
    try:
        GPU.select_provider("mystery", ["CPUExecutionProvider"])
    except ValueError:
        return
    raise AssertionError("unknown backend accepted")


def test_gpu_retry_policy_is_bounded_and_exponential():
    assert GPU.retry_delay(1) == 1
    assert GPU.retry_delay(3) == 4
    assert GPU.retry_delay(10) == 60


def test_gpu_worker_classifies_missing_model_as_permanent():
    assert GPU.is_permanent_error(FileNotFoundError("model absent"))
    assert not GPU.is_permanent_error(RuntimeError("temporary provider failure"))
