import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

MODULE = Path(__file__).resolve().parents[1] / "workers" / "jetstream_runtime.py"
SPEC = importlib.util.spec_from_file_location("aether_jetstream_runtime", MODULE)
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)


class FakeMessage:
    def __init__(self, data, deliveries=1):
        self.data = data
        self.metadata = SimpleNamespace(num_delivered=deliveries)
        self.acked = False
        self.nak_delay = None
        self.progress_count = 0

    async def ack(self):
        self.acked = True

    async def nak(self, delay=0):
        self.nak_delay = delay

    async def in_progress(self):
        self.progress_count += 1


class FakeJetStream:
    def __init__(self):
        self.published = []

    async def publish(self, subject, payload):
        self.published.append((subject, json.loads(payload)))


def test_retry_delay_is_exponential_and_bounded():
    assert [RUNTIME.retry_delay(i) for i in (1, 2, 3, 4, 5, 10)] == [1, 2, 4, 8, 16, 30]


def test_permanent_payload_error_is_not_retried():
    assert RUNTIME.is_permanent_error(ValueError("bad payload"))
    assert RUNTIME.is_permanent_error(TypeError("wrong type"))
    assert not RUNTIME.is_permanent_error(RuntimeError("temporary backend error"))


def test_transient_worker_error_is_nak_with_backoff():
    msg = FakeMessage(b'{"id":"task-1"}', deliveries=3)
    js = FakeJetStream()

    def handler(_task):
        raise RuntimeError("temporary failure")

    outcome = asyncio.run(RUNTIME.process_message(msg, js, handler, "cpu", "aether.cpu.results", "aether.cpu.dead"))
    assert outcome == "retry"
    assert msg.nak_delay == 4
    assert not msg.acked
    assert not js.published


def test_permanent_payload_error_is_dead_lettered_before_ack():
    msg = FakeMessage(b'{"id":"task-2"}')
    js = FakeJetStream()

    def handler(_task):
        raise ValueError("invalid input")

    outcome = asyncio.run(RUNTIME.process_message(msg, js, handler, "cpu", "aether.cpu.results", "aether.cpu.dead"))
    assert outcome == "dead_lettered"
    assert msg.acked
    assert [subject for subject, _ in js.published] == ["aether.cpu.dead", "aether.cpu.results"]
    assert js.published[0][1]["status"] == "dead_lettered"
    assert js.published[1][1]["status"] == "failed"


def test_exhausted_transient_error_moves_to_dead_letter():
    msg = FakeMessage(b'{"id":"task-3"}', deliveries=RUNTIME.MAX_DELIVERIES)
    js = FakeJetStream()

    def handler(_task):
        raise RuntimeError("exhausted")

    outcome = asyncio.run(RUNTIME.process_message(msg, js, handler, "cpu", "aether.cpu.results", "aether.cpu.dead"))
    assert outcome == "dead_lettered"
    assert msg.acked
    assert js.published[0][1]["deliveries"] == RUNTIME.MAX_DELIVERIES


def test_success_publishes_result_before_ack():
    msg = FakeMessage(b'{"id":"task-4"}')
    js = FakeJetStream()
    outcome = asyncio.run(
        RUNTIME.process_message(
            msg,
            js,
            lambda task: {"id": task["id"], "status": "completed"},
            "cpu",
            "aether.cpu.results",
            "aether.cpu.dead",
        )
    )
    assert outcome == "completed"
    assert js.published == [("aether.cpu.results", {"id": "task-4", "status": "completed"})]
    assert msg.acked


class FakeStreamInfo:
    def __init__(self):
        self.config = SimpleNamespace(
            subjects=["aether.cpu.tasks"],
            max_msgs=-1,
            max_bytes=-1,
            max_age=0,
            max_msg_size=-1,
        )


class FakeStreamManager:
    def __init__(self, existing=False):
        self.existing = existing
        self.created = None
        self.updated = None

    async def stream_info(self, _name):
        if not self.existing:
            raise RuntimeError("stream missing")
        return FakeStreamInfo()

    async def add_stream(self, **kwargs):
        self.created = kwargs

    async def update_stream(self, config=None, **kwargs):
        self.updated = config if config is not None else kwargs


def test_new_streams_have_bounded_retention():
    js = FakeStreamManager()
    asyncio.run(
        RUNTIME.ensure_stream(js, "AETHER_CPU_DLQ", ["aether.cpu.dead"], max_msgs=10000, max_bytes=64 * 1024 * 1024)
    )
    assert js.created["max_msgs"] == 10000
    assert js.created["max_bytes"] == 64 * 1024 * 1024
    assert js.created["max_age"] == 7 * 24 * 3600


def test_existing_streams_are_migrated_to_bounded_retention():
    js = FakeStreamManager(existing=True)
    asyncio.run(RUNTIME.ensure_stream(js, "AETHER_CPU", ["aether.cpu.tasks", "aether.cpu.results"]))
    assert js.updated.max_msgs == 50000
    assert js.updated.max_bytes == 256 * 1024 * 1024
    assert js.updated.max_age == 7 * 24 * 3600
    assert js.updated.max_msg_size == RUNTIME.MAX_MESSAGE_BYTES
    assert set(js.updated.subjects) == {"aether.cpu.tasks", "aether.cpu.results"}


def test_approval_result_is_published_before_ack():
    msg = FakeMessage(b'{"id":"task-approval"}')
    js = FakeJetStream()
    result = {
        "id": "task-approval",
        "status": "awaiting_human_approval",
        "approval_required": True,
        "execution": "not_executed",
    }
    outcome = asyncio.run(
        RUNTIME.process_message(
            msg,
            js,
            lambda _task: result,
            "agent",
            "aether.agent.results",
            "aether.agent.dead",
            approval_subject="aether.agent.approvals",
        )
    )
    assert outcome == "completed"
    assert [subject for subject, _ in js.published] == ["aether.agent.results", "aether.agent.approvals"]
    assert msg.acked


def test_oversized_task_is_dead_lettered_without_handler_execution():
    msg = FakeMessage(b"x" * (RUNTIME.MAX_MESSAGE_BYTES + 1))
    js = FakeJetStream()
    called = False

    def handler(_task):
        nonlocal called
        called = True
        return {"status": "completed"}

    outcome = asyncio.run(RUNTIME.process_message(msg, js, handler, "cpu", "aether.cpu.results", "aether.cpu.dead"))
    assert outcome == "dead_lettered"
    assert not called
    assert msg.acked
    assert "size limit" in js.published[0][1]["error"]


def test_long_running_handler_sends_ack_heartbeats(monkeypatch):
    import time

    monkeypatch.setattr(RUNTIME, "ACK_WAIT_SECONDS", 0.03)
    msg = FakeMessage(b'{"id":"slow-task"}')
    js = FakeJetStream()

    def handler(task):
        time.sleep(0.09)
        return {"id": task["id"], "status": "completed"}

    outcome = asyncio.run(RUNTIME.process_message(msg, js, handler, "cpu", "aether.cpu.results", "aether.cpu.dead"))
    assert outcome == "completed"
    assert msg.progress_count >= 1
    assert msg.acked


def test_delivery_ceiling_is_configurable_and_clamped(monkeypatch):
    monkeypatch.setenv("AETHER_MAX_DELIVERIES", "7")
    assert RUNTIME._max_deliveries() == 7
    monkeypatch.setenv("AETHER_MAX_DELIVERIES", "99")
    assert RUNTIME._max_deliveries() == 10
    monkeypatch.setenv("AETHER_MAX_DELIVERIES", "invalid")
    assert RUNTIME._max_deliveries() == 5


def test_unserializable_worker_result_is_dead_lettered():
    msg = FakeMessage(b'{"id":"bad-result"}')
    js = FakeJetStream()
    outcome = asyncio.run(
        RUNTIME.process_message(msg, js, lambda _task: object(), "cpu", "aether.cpu.results", "aether.cpu.dead")
    )
    assert outcome == "dead_lettered"
    assert msg.acked
    assert js.published[0][0] == "aether.cpu.dead"
    assert "not JSON serializable" in js.published[0][1]["error"]


def test_oversized_worker_result_is_dead_lettered():
    msg = FakeMessage(b'{"id":"large-result"}')
    js = FakeJetStream()
    outcome = asyncio.run(
        RUNTIME.process_message(
            msg,
            js,
            lambda _task: {"data": "x" * RUNTIME.MAX_MESSAGE_BYTES},
            "cpu",
            "aether.cpu.results",
            "aether.cpu.dead",
        )
    )
    assert outcome == "dead_lettered"
    assert msg.acked
    assert "result exceeds message size limit" in js.published[0][1]["error"]


def test_dead_letter_payload_cap_is_enforced_in_utf8_bytes():
    envelope = RUNTIME.dead_letter_envelope("cpu", {"text": "é" * 20000}, ValueError("invalid"), 5)
    assert len(envelope["task"].encode("utf-8")) <= RUNTIME.MAX_DEAD_LETTER_BYTES


def test_redelivery_after_worker_crashes_dead_letters_before_execution():
    msg = FakeMessage(b'{"id":"crash-loop"}', deliveries=RUNTIME.MAX_DELIVERIES + 1)
    js = FakeJetStream()
    called = False

    def handler(_task):
        nonlocal called
        called = True
        return {"status": "completed"}

    outcome = asyncio.run(RUNTIME.process_message(msg, js, handler, "cpu", "aether.cpu.results", "aether.cpu.dead"))
    assert outcome == "dead_lettered"
    assert not called
    assert msg.acked
    assert "delivery budget exhausted" in js.published[0][1]["error"]
