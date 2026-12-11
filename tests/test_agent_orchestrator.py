import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "agents" / "orchestrator.py"
SPEC = importlib.util.spec_from_file_location("aether_agent_orchestrator", MODULE)
AGENT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AGENT)


def test_allowlisted_read_only_tool_runs():
    result = AGENT.dispatch({"id": "t1", "tool": "sha256_text", "args": {"text": "abc"}},
                            {"allowed_tools": ["sha256_text"], "privileged_tools": []})
    assert result["ok"] is True
    assert result["result"]["sha256"] == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_privileged_tool_never_executes():
    result = AGENT.dispatch({"id": "t2", "tool": "host_tune", "args": {}},
                            {"allowed_tools": [], "privileged_tools": ["host_tune"]})
    assert result["approval_required"] is True
    assert result["execution"] == "not_executed"


def test_unknown_tool_denied():
    result = AGENT.dispatch({"id": "t3", "tool": "shell", "args": {"cmd": "id"}},
                            {"allowed_tools": [], "privileged_tools": []})
    assert result["status"] == "denied"


class _FakeAgentMessage:
    def __init__(self, data, deliveries=1):
        self.data = data
        self.metadata = type("Metadata", (), {"num_delivered": deliveries})()
        self.acked = False
        self.nak_delay = None

    async def ack(self):
        self.acked = True

    async def nak(self, delay=None):
        self.nak_delay = delay


class _FakeAgentJetStream:
    def __init__(self):
        self.published = []

    async def publish(self, subject, data):
        self.published.append((subject, data))


def test_agent_orchestrator_retries_transient_failures(monkeypatch):
    import asyncio
    import agents.orchestrator as orchestrator
    monkeypatch.setattr(orchestrator, "dispatch", lambda task, policy: (_ for _ in ()).throw(RuntimeError("transient")))
    js = _FakeAgentJetStream()
    msg = _FakeAgentMessage(b'{"id":"agent-retry","tool":"host_status","args":{}}', deliveries=2)
    outcome = asyncio.run(orchestrator.process_message(js, msg, {"allowed_tools": ["host_status"]}))
    assert outcome == "retry"
    assert msg.nak_delay == 2
    assert not msg.acked
    assert not js.published


def test_agent_orchestrator_dead_letters_exhausted_failures(monkeypatch):
    import asyncio
    import agents.orchestrator as orchestrator
    monkeypatch.setattr(orchestrator, "MAX_DELIVERIES", 2)
    monkeypatch.setattr(orchestrator, "dispatch", lambda task, policy: (_ for _ in ()).throw(RuntimeError("transient")))
    js = _FakeAgentJetStream()
    msg = _FakeAgentMessage(b'{"id":"agent-dlq","tool":"host_status","args":{}}', deliveries=2)
    outcome = asyncio.run(orchestrator.process_message(js, msg, {"allowed_tools": ["host_status"]}))
    assert outcome == "dead_lettered"
    assert msg.acked
    assert [subject for subject, _ in js.published] == ["aether.agent.deadletter", "aether.agent.results"]
