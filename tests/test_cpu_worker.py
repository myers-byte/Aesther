import importlib.util
from pathlib import Path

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


def test_cpu_worker_rejects_non_integer_payload():
    try:
        CPU.handle({"id": "cpu2", "kind": "sum_ints", "values": [1, "2"]})
    except ValueError:
        return
    raise AssertionError("non-integer payload was accepted")
