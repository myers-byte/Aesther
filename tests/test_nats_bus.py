import asyncio

import pytest

from aether.nats_bus import BusError, JetStreamBus


def test_agent_bus_is_read_only_allowlisted():
    bus = JetStreamBus("nats://localhost:4222")
    with pytest.raises(BusError) as error:
        bus.publish_agent("vm_start", {})
    assert error.value.status == 400
    with pytest.raises(BusError):
        bus.publish_agent("host_status", [])


def test_cpu_and_onnx_task_validation():
    bus = JetStreamBus("nats://localhost:4222")
    with pytest.raises(BusError):
        bus.publish_cpu("shell", {})
    with pytest.raises(BusError):
        bus.publish_cpu("sum_ints", {"values": [1, True]})
    with pytest.raises(BusError):
        bus.publish_cpu("onnx_inference", {"model": "../escape.onnx", "input": [1]})
    with pytest.raises(BusError):
        bus.publish_cpu("onnx_inference", {"model": "model.onnx", "input": [float("nan")]})
    with pytest.raises(BusError):
        bus.publish_cpu("onnx_inference", {"model": "model.onnx", "input": [1.0, 2.0], "shape": [1, 3]})
    with pytest.raises(BusError):
        bus.publish_cpu("unknown", {})


def test_legacy_gpu_route_is_cpu_only_and_deprecated(monkeypatch):
    bus = JetStreamBus("nats://localhost:4222")
    monkeypatch.setattr(
        bus, "publish_cpu", lambda kind, values: {"status": "published", "stream": "AETHER_CPU", "sequence": 1}
    )
    result = bus.publish_gpu("onnx_inference", {"model": "model.onnx", "input": [1.0]})
    assert result["stream"] == "AETHER_CPU"
    assert result["execution_backend"] == "CPUExecutionProvider"
    assert result["deprecated_gpu_route"] is True


def test_nats_bus_uses_explicit_token_authentication(monkeypatch):
    monkeypatch.setenv("AETHER_NATS_TOKEN", "test-nats-token")
    assert JetStreamBus()._auth_options() == {"token": "test-nats-token"}


def test_nats_bus_requires_token_even_for_loopback(monkeypatch):
    monkeypatch.delenv("AETHER_NATS_TOKEN", raising=False)
    with pytest.raises(BusError, match="AETHER_NATS_TOKEN is required"):
        JetStreamBus("nats://127.0.0.1:4222")._auth_options()
    with pytest.raises(BusError, match="AETHER_NATS_TOKEN is required"):
        JetStreamBus("nats://nats:4222")._auth_options()


def test_jetstream_uses_configured_ca_for_tls_verification(monkeypatch):
    monkeypatch.setenv("AETHER_NATS_CA_FILE", "/run/aether/nats-ca/ca.crt")
    monkeypatch.setattr("aether.nats_bus.ssl.create_default_context", lambda cafile: ("verified-ca", cafile))
    assert JetStreamBus()._tls_options() == {"tls": ("verified-ca", "/run/aether/nats-ca/ca.crt")}


def test_jetstream_message_size_is_bounded_before_connect():
    bus = JetStreamBus("nats://localhost:4222")

    async def oversized():
        await bus._publish(
            "agent", "aether.agent.tasks", {"id": "x", "tool": "sha256_text", "args": {"text": "x" * 20000}}
        )

    with pytest.raises(BusError) as error:
        asyncio.run(oversized())
    assert error.value.status == 413


def test_results_limit_is_bounded():
    bus = JetStreamBus()
    with pytest.raises(BusError):
        bus.results(1000)


def test_results_expose_persisted_cpu_and_agent_dead_letters(monkeypatch):
    bus = JetStreamBus("nats://localhost:4222")

    class Message:
        def __init__(self, subject, seq):
            self.subject = subject
            self.seq = seq
            self.data = b'{"status":"dead_lettered"}'

    class JetStream:
        async def get_last_msg(self, stream, subject):
            if stream == "AETHER_AGENT_DLQ":
                return Message(subject, 11)
            if stream == "AETHER_CPU_DLQ":
                return Message(subject, 12)
            raise RuntimeError("no stored result")

    class Connection:
        def jetstream(self):
            return JetStream()

        async def drain(self):
            return None

    async def connect():
        return Connection()

    monkeypatch.setattr(bus, "_connect", connect)
    result = asyncio.run(bus._results(10))["results"]
    kinds = {item["kind"] for item in result}
    assert "agent-dead" in kinds
    assert "cpu-dead" in kinds
    assert all(item["data"]["status"] == "dead_lettered" for item in result)


def test_results_return_history_and_skip_interleaved_tasks(monkeypatch):
    class Message:
        def __init__(self, seq, subject):
            self.seq, self.subject, self.data = seq, subject, b'{"seq": %d}' % seq

    # Tasks and results alternate on the CPU stream; sequence 4 has expired.
    log = {seq: Message(seq, "aether.cpu.results" if seq % 2 == 0 else "aether.cpu.tasks") for seq in range(1, 9)}
    del log[4]

    class JetStream:
        async def get_last_msg(self, stream, subject):
            return max((m for m in log.values() if m.subject == subject), key=lambda m: m.seq)

        async def get_msg(self, stream, seq):
            return log[seq]

    class Connection:
        def jetstream(self):
            return JetStream()

        async def drain(self):
            return None

    async def connect(self):
        return Connection()

    monkeypatch.setattr(JetStreamBus, "_connect", connect)
    cpu = [item["sequence"] for item in JetStreamBus().results()["results"] if item["kind"] == "cpu"]
    assert cpu == [2, 6, 8]
    assert [r["sequence"] for r in JetStreamBus().results(limit=2)["results"] if r["kind"] == "cpu"] == [6, 8]
