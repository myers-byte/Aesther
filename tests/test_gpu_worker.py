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

class _FakeMetadata:
    def __init__(self, deliveries):
        self.num_delivered = deliveries


class _FakeMessage:
    def __init__(self, data, deliveries=1):
        self.data = data
        self.metadata = _FakeMetadata(deliveries)
        self.acked = False
        self.nak_delay = None

    async def ack(self):
        self.acked = True

    async def nak(self, delay=None):
        self.nak_delay = delay


class _FakeJetStream:
    def __init__(self):
        self.published = []

    async def publish(self, subject, data):
        self.published.append((subject, data))


def test_gpu_transient_failure_is_retried(monkeypatch):
    import asyncio
    monkeypatch.setattr(GPU, "handle", lambda task: (_ for _ in ()).throw(RuntimeError("provider unavailable")))
    js = _FakeJetStream()
    msg = _FakeMessage(b'{"id":"gpu-retry","kind":"capability_probe"}', deliveries=1)
    outcome = asyncio.run(GPU.process_message(js, msg))
    assert outcome == "retry"
    assert msg.nak_delay == 1
    assert not msg.acked
    assert js.published == []


def test_gpu_exhausted_delivery_is_dead_lettered(monkeypatch):
    import asyncio
    monkeypatch.setattr(GPU, "MAX_DELIVERIES", 2)
    monkeypatch.setattr(GPU, "handle", lambda task: (_ for _ in ()).throw(RuntimeError("provider unavailable")))
    js = _FakeJetStream()
    msg = _FakeMessage(b'{"id":"gpu-dlq","kind":"capability_probe"}', deliveries=2)
    outcome = asyncio.run(GPU.process_message(js, msg))
    assert outcome == "dead_lettered"
    assert msg.acked
    assert [subject for subject, _ in js.published] == ["aether.gpu.deadletter", "aether.gpu.results"]
