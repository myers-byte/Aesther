import hashlib
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from aether.mini.echo import EchoHTTPServer, EchoJournal


@pytest.fixture(autouse=True)
def echo_key(monkeypatch):
    monkeypatch.setenv("AETHER_ECHO_HMAC_KEY", "ci-echo-hmac-key-with-at-least-32-bytes")


def test_journal_is_append_only_hash_chained_and_replay_verifiable(tmp_path):
    path = tmp_path / "echo.jsonl"
    journal = EchoJournal(path)
    journal.record("host.event", {"event": "ready", "value": 1})
    journal.record("host.event", {"event": "stopped", "value": 2})
    live_digest = journal.digest
    journal.close()

    replay = EchoJournal.verify(path)
    assert replay["entries"] == 2
    assert replay["live_digest"] == live_digest
    assert replay["digest"] == live_digest
    assert replay["identical"] is True
    assert replay["duration_seconds"] >= 0
    assert (tmp_path / "echo.jsonl.seal").stat().st_mode & 0o777 == 0o600


def test_journal_detects_tampering(tmp_path):
    path = tmp_path / "echo.jsonl"
    journal = EchoJournal(path)
    journal.record("host.event", {"event": "ready"})
    journal.close()
    path.write_bytes(path.read_bytes().replace(b"ready", b"other"))
    with pytest.raises(ValueError, match="digest mismatch"):
        EchoJournal.verify(path)


def test_authenticated_seal_detects_recomputed_chain_tampering(tmp_path):
    path = tmp_path / "echo.jsonl"
    journal = EchoJournal(path)
    journal.record("host.event", {"event": "ready", "value": 1})
    journal.record("host.event", {"event": "stopped", "value": 2})
    journal.close()

    rows = [json.loads(line) for line in path.read_text(encoding="ascii").splitlines()]
    previous = "0" * 64
    for row in rows:
        row["previous"] = previous
        row["fields"]["value"] = row["fields"]["value"] + 10
        body = {key: value for key, value in row.items() if key != "digest"}
        digest = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        ).hexdigest()
        row["digest"] = digest
        previous = digest
    path.write_text(
        "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows), encoding="ascii"
    )
    with pytest.raises(ValueError, match="authenticated seal"):
        EchoJournal.verify(path)


def test_existing_journal_or_seal_is_not_overwritten(tmp_path):
    path = tmp_path / "echo.jsonl"
    path.write_text("existing\n", encoding="ascii")
    with pytest.raises(ValueError, match="already exists"):
        EchoJournal(path)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_args):
        pass


def test_shadow_server_records_without_changing_http_response(tmp_path):
    path = tmp_path / "server.jsonl"
    server = EchoHTTPServer(("127.0.0.1", 0), _Handler, journal=EchoJournal(path))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/health", timeout=3) as response:
            assert response.status == 200
            assert response.read() == b"ok"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
    result = EchoJournal.verify(path)
    assert result["entries"] >= 5
    assert result["digest"] != "0" * 64


def test_observer_failure_is_sealed_as_failed_and_cannot_pass_gate(tmp_path):
    path = tmp_path / "failed.jsonl"
    journal = EchoJournal(path)
    server = EchoHTTPServer(("127.0.0.1", 0), _Handler, journal=journal)

    def fail_record(*_args, **_kwargs):
        raise OSError("simulated journal failure")

    journal.record = fail_record
    server._observe("test.failure", {})
    server.server_close()
    with pytest.raises(ValueError, match="authenticated seal"):
        EchoJournal.verify(path)


def test_authenticated_journal_requires_hmac_key_before_file_creation(tmp_path, monkeypatch):
    monkeypatch.delenv("AETHER_ECHO_HMAC_KEY", raising=False)
    path = tmp_path / "unconfigured.jsonl"
    with pytest.raises(ValueError, match="at least 32 bytes"):
        EchoJournal(path)
    assert not path.exists()
    assert not Path(str(path) + ".seal").exists()
