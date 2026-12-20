import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "agents" / "orchestrator.py"
SPEC = importlib.util.spec_from_file_location("aether_agent_orchestrator", MODULE)
AGENT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AGENT)


def test_nats_auth_options_use_client_token(monkeypatch):
    monkeypatch.setenv("NATS_TOKEN", "test-nats-token")
    assert AGENT.nats_auth_options() == {"token": "test-nats-token"}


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
