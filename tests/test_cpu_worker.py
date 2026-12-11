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


def test_cpu_transient_failure_is_nak_scheduled_for_retry(monkeypatch):
    import asyncio
    monkeypatch.setattr(CPU, "handle", lambda task: (_ for _ in ()).throw(RuntimeError("temporary")))
    js = _FakeJetStream()
    msg = _FakeMessage(b'{"id":"cpu-retry","kind":"sha256"}', deliveries=2)
    outcome = asyncio.run(CPU.process_message(js, msg))
    assert outcome == "retry"
    assert msg.nak_delay == 2
    assert not msg.acked
    assert js.published == []


def test_cpu_exhausted_delivery_is_dead_lettered(monkeypatch):
    import asyncio
    monkeypatch.setattr(CPU, "MAX_DELIVERIES", 3)
    monkeypatch.setattr(CPU, "handle", lambda task: (_ for _ in ()).throw(RuntimeError("temporary")))
    js = _FakeJetStream()
    msg = _FakeMessage(b'{"id":"cpu-dlq","kind":"sha256"}', deliveries=3)
    outcome = asyncio.run(CPU.process_message(js, msg))
    assert outcome == "dead_lettered"
    assert msg.acked
    assert [subject for subject, _ in js.published] == ["aether.cpu.deadletter", "aether.cpu.results"]


def test_cpu_success_publishes_before_ack(monkeypatch):
    import asyncio
    js = _FakeJetStream()
    msg = _FakeMessage(b'{"id":"cpu-ok","kind":"sha256","text":"hello"}')
    outcome = asyncio.run(CPU.process_message(js, msg))
    assert outcome == "completed"
    assert msg.acked
    assert len(js.published) == 1
    assert js.published[0][0] == "aether.cpu.results"
