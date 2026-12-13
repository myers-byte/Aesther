import importlib.util
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "workers" / "cpu" / "worker.py"
SPEC = importlib.util.spec_from_file_location("aether_cpu_worker", MODULE)
CPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CPU)


def test_bounded_cpu_task():
    result = CPU.handle({"id": "cpu1", "kind": "sum_ints", "values": [1, 2, 3]})
    assert result["result"]["sum"] == 6
    assert result["result"]["execution_backend"] == "python-cpu"


def test_cpu_worker_rejects_non_integer_payload():
    with pytest.raises(ValueError):
        CPU.handle({"id": "cpu2", "kind": "sum_ints", "values": [1, "2"]})


def test_unknown_or_gpu_task_fails_closed():
    with pytest.raises(ValueError, match="unsupported CPU task"):
        CPU.handle({"id": "cpu3", "kind": "cuda_kernel"})


def test_model_path_rejects_traversal_and_absolute_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(CPU, "MODEL_ROOT", tmp_path.resolve())
    with pytest.raises(ValueError):
        CPU.resolve_model("../escape.onnx")
    with pytest.raises(ValueError):
        CPU.resolve_model("/tmp/escape.onnx")


def test_model_path_rejects_symlink_escape(tmp_path, monkeypatch):
    outside = tmp_path.parent / "outside.onnx"
    outside.write_bytes(b"not-a-model")
    (tmp_path / "escape.onnx").symlink_to(outside)
    monkeypatch.setattr(CPU, "MODEL_ROOT", tmp_path.resolve())
    with pytest.raises(ValueError, match="escapes"):
        CPU.resolve_model("escape.onnx")
