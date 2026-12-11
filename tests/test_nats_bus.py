import asyncio
import pytest
from aether.nats_bus import BusError,JetStreamBus

def test_agent_bus_is_read_only_allowlisted():
    bus=JetStreamBus("nats://localhost:4222")
    with pytest.raises(BusError) as error:
        bus.publish_agent("vm_start",{})
    assert error.value.status==400
    with pytest.raises(BusError):
        bus.publish_agent("host_status",[])

def test_cpu_and_gpu_task_validation():
    bus=JetStreamBus("nats://localhost:4222")
    with pytest.raises(BusError): bus.publish_cpu("shell",{})
    with pytest.raises(BusError): bus.publish_cpu("sum_ints",{"values":[1,True]})
    with pytest.raises(BusError): bus.publish_gpu("onnx_inference",{"model":"../escape.onnx","input":[1]})
    with pytest.raises(BusError): bus.publish_gpu("unknown",{})

def test_jetstream_message_size_is_bounded_before_connect():
    bus=JetStreamBus("nats://localhost:4222")
    async def oversized():
        await bus._publish("agent","aether.agent.tasks",{"id":"x","tool":"sha256_text","args":{"text":"x"*20000}})
    with pytest.raises(BusError) as error:
        asyncio.run(oversized())
    assert error.value.status==413

def test_results_limit_is_bounded():
    bus=JetStreamBus()
    with pytest.raises(BusError):
        bus.results(1000)


def test_results_include_dead_letter_streams(monkeypatch):
    class Message:
        def __init__(self, subject):
            self.subject = subject
            self.seq = 9
            self.data = b'{"status":"dead_lettered"}'

    class JetStream:
        async def get_last_msg(self, stream, subject):
            if subject.endswith(".deadletter"):
                return Message(subject)
            raise RuntimeError("no messages")

    class Connection:
        def jetstream(self):
            return JetStream()

        async def drain(self):
            return None

    bus = JetStreamBus("nats://localhost:4222")

    async def fake_connect():
        return Connection()

    monkeypatch.setattr(bus, "_connect", fake_connect)
    result = asyncio.run(bus._results(20))
    assert {item["kind"] for item in result["results"]} == {
        "agent_deadletter", "cpu_deadletter", "gpu_deadletter"
    }
