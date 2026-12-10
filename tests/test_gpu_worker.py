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
