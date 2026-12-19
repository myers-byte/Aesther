import pytest

from agents.orchestrator import nats_auth_options as agent_auth_options
from workers.cpu.worker import nats_auth_options as cpu_auth_options


def test_agent_and_cpu_clients_fail_closed_without_nats_token(monkeypatch):
    monkeypatch.delenv("NATS_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="NATS_TOKEN is required"):
        agent_auth_options()
    with pytest.raises(RuntimeError, match="NATS_TOKEN is required"):
        cpu_auth_options()


def test_agent_and_cpu_clients_pass_explicit_nats_token(monkeypatch):
    monkeypatch.setenv("NATS_TOKEN", "test-nats-token")
    assert agent_auth_options() == {"token": "test-nats-token"}
    assert cpu_auth_options() == {"token": "test-nats-token"}
