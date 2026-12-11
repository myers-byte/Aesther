import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "workers" / "cpu" / "worker.py"
SPEC = importlib.util.spec_from_file_location("aether_cpu_worker", MODULE)
CPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CPU)


def test_bounded_cpu_task():
    result = CPU.handle({"id": "cpu1", "kind": "sum_ints", "values": [1, 2, 3]})
    assert result["result"]["sum"] == 6


def test_cpu_worker_rejects_non_integer_payload():
    try:
        CPU.handle({"id": "cpu2", "kind": "sum_ints", "values": [1, "2"]})
    except ValueError:
        return
    raise AssertionError("non-integer payload was accepted")


def test_cpu_retry_policy_is_bounded_and_exponential():
    assert CPU.retry_delay(1) == 1
    assert CPU.retry_delay(2) == 2
    assert CPU.retry_delay(7) == 60
    assert CPU.retry_delay(100) == 60


def test_cpu_worker_classifies_validation_as_permanent():
    assert CPU.is_permanent_error(ValueError("bad input"))
    assert not CPU.is_permanent_error(RuntimeError("temporary service error"))
