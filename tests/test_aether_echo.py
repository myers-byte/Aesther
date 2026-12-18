import hashlib
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler

import pytest

from aether.mini.echo import EchoHTTPServer, EchoJournal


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


def test_journal_detects_tampering(tmp_path):
    path = tmp_path / "echo.jsonl"
    journal = EchoJournal(path)
    journal.record("host.event", {"event": "ready"})
    journal.close()
    path.write_bytes(path.read_bytes().replace(b"ready", b"other"))
    with pytest.raises(ValueError, match="digest mismatch"):
        EchoJournal.verify(path)


def test_existing_journal_is_not_overwritten(tmp_path):
    path = tmp_path / "echo.jsonl"
    path.write_text("existing\\n", encoding="ascii")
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
