import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

MODULE = Path(__file__).resolve().parents[1] / "workers" / "cpu" / "worker.py"
SPEC = importlib.util.spec_from_file_location("aether_cpu_worker", MODULE)
CPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CPU)


def test_nats_auth_options_use_client_token(monkeypatch):
    monkeypatch.setenv("NATS_TOKEN", "test-nats-token")
    assert CPU.nats_auth_options() == {"token": "test-nats-token"}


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


def test_shape_validation_is_strict():
    model_input = SimpleNamespace(shape=[1, 2])
    assert CPU._shape_for(model_input, [1.0, 2.0], None) == [1, 2]
    with pytest.raises(ValueError, match="does not match"):
        CPU._shape_for(model_input, [1.0, 2.0, 3.0], None)
    with pytest.raises(ValueError, match="positive integer"):
        CPU._shape_for(model_input, [1.0, 2.0], [1, 0])


def test_onnx_inference_uses_cpu_provider_only(monkeypatch, tmp_path):
    class FakeArray:
        dtype = SimpleNamespace(kind="f")
        size = 2

        def reshape(self, _shape):
            return self

        def tolist(self):
            return [1.0, 2.0]

    class FakeNumpy:
        float32 = "float32"

        @staticmethod
        def asarray(_values, dtype=None):
            return FakeArray()

        @staticmethod
        def isfinite(_array):
            return SimpleNamespace(all=lambda: True)

    class FakeSession:
        def get_providers(self):
            return ["CPUExecutionProvider"]

        def get_inputs(self):
            return [SimpleNamespace(name="input", type="tensor(float)", shape=[1, 2])]

        def run(self, _outputs, _feeds):
            return [FakeArray()]

    class FakeOrt:
        class ExecutionMode:
            ORT_SEQUENTIAL = "sequential"

        class SessionOptions:
            pass

        @staticmethod
        def InferenceSession(_path, sess_options=None, providers=None):
            assert providers == ["CPUExecutionProvider"]
            return FakeSession()

    monkeypatch.setitem(sys.modules, "numpy", FakeNumpy)
    monkeypatch.setitem(sys.modules, "onnxruntime", FakeOrt)
    monkeypatch.setattr(CPU, "resolve_model", lambda _name: tmp_path / "model.onnx")
    result = CPU.infer_cpu({"model": "model.onnx", "input": [1.0, 2.0]})
    assert result["execution_backend"] == "CPUExecutionProvider"
    assert result["device"] == "CPU"
    assert result["outputs"] == [[1.0, 2.0]]


def test_real_onnx_model_executes_on_cpu_provider(tmp_path, monkeypatch):
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper

    model_input = helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, 2])
    model_output = helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 2])
    identity = helper.make_node("Identity", ["input"], ["output"])
    graph = helper.make_graph([identity], "cpu_identity", [model_input], [model_output])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 10
    onnx.checker.check_model(model)
    onnx.save(model, tmp_path / "identity.onnx")

    monkeypatch.setattr(CPU, "MODEL_ROOT", tmp_path.resolve())
    result = CPU.infer_cpu({"model": "identity.onnx", "input": [2.5, -3.0]})
    assert result["execution_backend"] == "CPUExecutionProvider"
    assert result["device"] == "CPU"
    assert result["input_shape"] == [1, 2]
    assert result["outputs"] == [[[2.5, -3.0]]]
