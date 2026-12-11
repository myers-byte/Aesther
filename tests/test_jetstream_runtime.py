import asyncio
from workers.runtime import MAX_DELIVERIES, handle_delivery, retry_delay


class FakeMetadata:
    num_delivered = 1
    class Sequence:
        stream = 42
    sequence = Sequence()


class FakeMessage:
    data = b'{"id":"task-1","kind":"example"}'
    def __init__(self, deliveries=1):
        self.meta = FakeMetadata()
        self.meta.num_delivered = deliveries
        self.acked = False
        self.nak_delay = None
    async def metadata(self):
        return self.meta
    async def ack(self):
        self.acked = True
    async def nak(self, delay=0):
        self.nak_delay = delay


class FakeJetStream:
    def __init__(self):
        self.published = []
    async def publish(self, subject, payload, headers=None):
        self.published.append((subject, payload, headers or {}))


def test_retry_delay_is_exponential_and_bounded():
    assert retry_delay(1) == 1
    assert retry_delay(2) == 2
    assert retry_delay(3) == 4
    assert retry_delay(20) == 30


def test_transient_worker_failure_is_nakd_before_delivery_budget():
    async def run():
        js = FakeJetStream()
        msg = FakeMessage(deliveries=2)
        def handler(_task):
            raise RuntimeError("temporary accelerator failure")
        result = await handle_delivery(js, msg, handler, "result", "dead", "cpu")
        assert result == "retry_scheduled"
        assert msg.nak_delay == 2
        assert msg.acked is False
        assert js.published == []
    asyncio.run(run())


def test_permanent_invalid_task_is_reported_and_dead_lettered():
    async def run():
        js = FakeJetStream()
        msg = FakeMessage()
        def handler(_task):
            raise ValueError("invalid task schema")
        result = await handle_delivery(js, msg, handler, "result", "dead", "cpu")
        assert result == "dead_lettered"
        assert msg.acked is True
        assert [item[0] for item in js.published] == ["result", "dead"]
        assert js.published[0][2]["Nats-Msg-Id"] == "cpu-result-task-1-42"
    asyncio.run(run())


def test_transient_failure_at_delivery_limit_goes_to_dead_letter():
    async def run():
        js = FakeJetStream()
        msg = FakeMessage(deliveries=MAX_DELIVERIES)
        def handler(_task):
            raise RuntimeError("repeated transient failure")
        result = await handle_delivery(js, msg, handler, "result", "dead", "gpu")
        assert result == "dead_lettered"
        assert msg.acked is True
        assert [item[0] for item in js.published] == ["result", "dead"]
    asyncio.run(run())


def test_success_is_published_before_ack_with_deduplication_id():
    async def run():
        js = FakeJetStream()
        msg = FakeMessage()
        result = await handle_delivery(
            js, msg, lambda task: {"id": task["id"], "status": "completed"},
            "result", "dead", "cpu"
        )
        assert result == "completed"
        assert js.published[0][0] == "result"
        assert js.published[0][2]["Nats-Msg-Id"] == "cpu-result-task-1-42"
        assert msg.acked is True
    asyncio.run(run())
