import pytest

from aether.security import require_bind, require_loopback


def test_loopback_allowed():
    require_loopback("127.0.0.1")
    require_loopback("localhost")
    require_bind("127.0.0.1", None)


def test_remote_bind_rejected_without_explicit_gate(monkeypatch):
    monkeypatch.delenv("AETHER_ALLOW_REMOTE_BIND", raising=False)
    with pytest.raises(RuntimeError):
        require_bind("0.0.0.0", "secret")


def test_remote_bind_requires_operator_token(monkeypatch):
    monkeypatch.setenv("AETHER_ALLOW_REMOTE_BIND", "1")
    with pytest.raises(RuntimeError):
        require_bind("0.0.0.0", "")
    with pytest.raises(RuntimeError, match="TLS_CERT"):
        require_bind("0.0.0.0", "secret")


def test_remote_bind_requires_existing_tls_material(monkeypatch, tmp_path):
    cert = tmp_path / "server.crt"
    key = tmp_path / "server.key"
    cert.write_text("test certificate placeholder")
    key.write_text("test private key placeholder")
    monkeypatch.setenv("AETHER_ALLOW_REMOTE_BIND", "1")
    monkeypatch.setenv("AETHER_TLS_CERT", str(cert))
    monkeypatch.setenv("AETHER_TLS_KEY", str(key))
    require_bind("0.0.0.0", "secret")


def test_loopback_published_container_requires_explicit_gate_and_host_allowlist(monkeypatch):
    monkeypatch.setenv("AETHER_ALLOW_REMOTE_BIND", "1")
    monkeypatch.setenv("AETHER_LOOPBACK_PUBLISHED_CONTAINER", "1")
    monkeypatch.setenv("AETHER_ALLOWED_HOSTS", "")
    with pytest.raises(RuntimeError, match="AETHER_ALLOWED_HOSTS"):
        require_bind("0.0.0.0", "secret")
    monkeypatch.setenv("AETHER_ALLOWED_HOSTS", "127.0.0.1,localhost")
    require_bind("0.0.0.0", "secret")


def test_untrusted_remote_bind_still_requires_tls(monkeypatch):
    monkeypatch.setenv("AETHER_ALLOW_REMOTE_BIND", "1")
    monkeypatch.delenv("AETHER_LOOPBACK_PUBLISHED_CONTAINER", raising=False)
    monkeypatch.delenv("AETHER_TLS_CERT", raising=False)
    monkeypatch.delenv("AETHER_TLS_KEY", raising=False)
    with pytest.raises(RuntimeError, match="TLS_CERT"):
        require_bind("0.0.0.0", "secret")


def test_qemu_guest_flag_cannot_bypass_remote_bind_tls(monkeypatch):
    monkeypatch.setenv("AETHER_QEMU_GUEST_TEST", "1")
    monkeypatch.delenv("AETHER_ALLOW_REMOTE_BIND", raising=False)
    monkeypatch.delenv("AETHER_LOOPBACK_PUBLISHED_CONTAINER", raising=False)
    monkeypatch.delenv("AETHER_TLS_CERT", raising=False)
    monkeypatch.delenv("AETHER_TLS_KEY", raising=False)
    with pytest.raises(RuntimeError, match="AETHER_ALLOW_REMOTE_BIND"):
        require_bind("0.0.0.0", "secret")

    monkeypatch.setenv("AETHER_ALLOW_REMOTE_BIND", "1")
    with pytest.raises(RuntimeError, match="TLS_CERT"):
        require_bind("0.0.0.0", "secret")
