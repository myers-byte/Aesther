import pytest
from aether.security import require_bind,require_loopback
def test_loopback_allowed():
    require_loopback("127.0.0.1"); require_loopback("localhost"); require_bind("127.0.0.1",None)
def test_remote_bind_rejected_without_explicit_gate(monkeypatch):
    monkeypatch.delenv("AETHER_ALLOW_REMOTE_BIND",raising=False)
    with pytest.raises(RuntimeError): require_bind("0.0.0.0","secret")
def test_remote_bind_requires_operator_token(monkeypatch):
    monkeypatch.setenv("AETHER_ALLOW_REMOTE_BIND","1")
    with pytest.raises(RuntimeError): require_bind("0.0.0.0","")
    require_bind("0.0.0.0","secret")
