import json
from urllib.error import URLError

import pytest

from aether.ai import AIError, OllamaClient


class FakeResponse:
    def __init__(self, payload):
        self.data = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        return self.data if size < 0 else self.data[:size]


def test_local_ollama_status_and_generate(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request)
        if request.full_url.endswith("/api/tags"):
            return FakeResponse({"models": [{"name": "qwen2.5:1.5b"}]})
        return FakeResponse({"response": "local answer", "done": True, "eval_count": 12})

    monkeypatch.setattr("aether.ai.urlopen", fake_urlopen)
    client = OllamaClient("http://ollama:11434", "qwen2.5:1.5b")
    status = client.status()
    assert status["available"] and status["model_available"]
    result = client.generate("Explain QEMU TCG briefly")
    assert result["response"] == "local answer"
    assert len(calls) == 3
    assert calls[-1].full_url.endswith("/api/generate")


def test_local_ollama_requires_configured_model(monkeypatch):
    client = OllamaClient("http://ollama:11434", "")
    with pytest.raises(AIError) as error:
        client.generate("hello")
    assert error.value.status == 409


def test_local_ollama_rejects_oversized_prompt():
    client = OllamaClient("http://ollama:11434", "model")
    with pytest.raises(AIError) as error:
        client.generate("x" * 8001)
    assert error.value.status == 400


def test_local_ollama_unavailable_is_explicit(monkeypatch):
    def unavailable(*args, **kwargs):
        raise URLError("connection refused")

    monkeypatch.setattr("aether.ai.urlopen", unavailable)
    with pytest.raises(AIError) as error:
        OllamaClient("http://ollama:11434", "model").status()
    assert error.value.status == 503
