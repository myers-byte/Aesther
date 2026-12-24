import http.client
import json
import socket
import subprocess
import sys
import types

import pytest

from aether import modelgate
from aether.ledger import Ledger
from aether.modelgate import ModelGate, secrets_in


class Model:
    answer = "hello"

    def chat(self, messages, max_tokens):
        return {"text": self.answer, "tokens": 5}


@pytest.fixture
def gate(tmp_path):
    guest = types.SimpleNamespace(agent_dir=tmp_path)
    gate = ModelGate(types.SimpleNamespace(get=lambda _: guest), Model(), Ledger(tmp_path / "l.sqlite3"), lambda _: 20)
    gate.refresh({"web": {"features": {"ai": True}}, "other": {"features": {}}})
    yield gate
    gate.stop()


def ask(path, text, where="/v1/chat/completions"):
    connection = http.client.HTTPConnection("x")
    connection.sock = socket.socket(socket.AF_UNIX)
    connection.sock.connect(str(path))
    body = json.dumps({"messages": [{"role": "user", "content": text}]})
    connection.request("POST", where, body)
    answer = connection.getresponse()
    return answer.status, json.loads(answer.read())


def test_a_guest_gets_answers_a_daily_limit_and_nothing_else(gate, tmp_path):
    path = tmp_path / "model.sock"
    assert path.stat().st_mode & 0o777 == 0o600
    assert ask(path, "hi")[1]["choices"][0]["message"]["content"] == "hello"
    assert ask(path, "hi", "/api/jobs")[0] == 404
    ask(path, "x" * 60)
    status, answer = ask(path, "hi")
    assert status == 429 and "20 tokens" in answer["error"]["message"]
    gate.clock = lambda: 9e9  # another day
    assert ask(path, "hi")[0] == 200


@pytest.mark.parametrize(
    "text",
    [
        "-----BEGIN RSA PRIVATE KEY-----\nabc",
        "key AKIAIOSFODNN7EXAMPLE",
        "ghp_" + "a" * 36,
        "card 4242 4242 4242 4242",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0." + "a" * 30,
    ],
)
def test_secrets_are_stopped_both_ways_and_never_recorded(gate, tmp_path, text):
    assert ask(tmp_path / "model.sock", text)[0] == 403
    gate.engine.answer = text
    try:
        status, answer = ask(tmp_path / "model.sock", "hi")
    finally:
        Model.answer = "hello"
    assert status == 403 and text not in json.dumps(answer)
    assert text not in json.dumps(gate.ledger.entries()) and gate.ledger.entries(event="ai_refused")


def test_ordinary_text_is_not_mistaken_for_a_secret():
    assert secrets_in("order 1234567890123, call 020 7946 0958, pi 3.14159265358979323846, 0000000000000000") == []


def test_the_gate_closes_with_the_guest_and_the_relay_joins_the_two_ends(gate, tmp_path):
    path = tmp_path / "model.sock"
    body = b'{"messages":[{"role":"user","content":"hi"}]}'
    request = b"POST /v1/chat/completions HTTP/1.0\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)
    command = [sys.executable, "-I", "-S", modelgate.__file__, str(path)]
    assert b'"content": "hello"' in subprocess.run(command, input=request, capture_output=True, timeout=20).stdout
    gate.refresh({})
    with pytest.raises(OSError):
        ask(path, "hi")
