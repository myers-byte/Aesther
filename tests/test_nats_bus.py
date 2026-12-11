import asyncio
import pytest
from aether.nats_bus import BusError,JetStreamBus,STREAMS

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


def test_agent_cpu_gpu_deadletter_streams_are_registered():
    assert STREAMS["agent-dead"][0] == "AETHER_AGENT_DLQ"
    assert STREAMS["cpu-dead"][0] == "AETHER_CPU_DLQ"
    assert STREAMS["gpu-dead"][0] == "AETHER_GPU_DLQ"
