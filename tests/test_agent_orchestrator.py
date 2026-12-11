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


def test_agent_worker_rejects_invalid_and_denied_tasks_for_dead_letter():
    policy = {"allowed_tools": [], "privileged_tools": []}
    try:
        AGENT.handle_agent_task({"id": "t4", "tool": "shell", "args": {}}, policy)
    except ValueError as error:
        assert "not allowlisted" in str(error)
    else:
        raise AssertionError("denied agent task did not enter terminal failure path")


def test_agent_worker_preserves_human_approval_state():
    policy = {"allowed_tools": [], "privileged_tools": ["host_tune"]}
    result = AGENT.handle_agent_task({"id": "t5", "tool": "host_tune", "args": {}}, policy)
    assert result["status"] == "awaiting_human_approval"
    assert result["execution"] == "not_executed"


def test_agent_worker_rejects_non_object_task():
    try:
        AGENT.handle_agent_task(None, {"allowed_tools": [], "privileged_tools": []})
    except ValueError as error:
        assert "task must be an object" in str(error)
    else:
        raise AssertionError("non-object agent task was accepted")


def test_agent_worker_enforces_message_size_limit():
    task = {"id": "t6", "tool": "sha256_text", "args": {"text": "x" * AGENT.MAX_MESSAGE}}
    try:
        AGENT.handle_agent_task(task, {"allowed_tools": ["sha256_text"], "privileged_tools": []})
    except ValueError as error:
        assert "16 KiB" in str(error)
    else:
        raise AssertionError("oversized agent task was accepted")
