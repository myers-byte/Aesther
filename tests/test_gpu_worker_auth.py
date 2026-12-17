import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "workers" / "gpu" / "worker.py"
SPEC = importlib.util.spec_from_file_location("aether_gpu_worker", MODULE)
GPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GPU)


def test_nats_auth_options_use_client_token(monkeypatch):
    monkeypatch.setenv("NATS_TOKEN", "test-nats-token")
    assert GPU.nats_auth_options() == {"token": "test-nats-token"}
