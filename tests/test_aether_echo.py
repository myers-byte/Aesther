import hashlib
import json

import pytest

from aether.mini.echo import EchoJournal


def test_journal_is_append_only_hash_chained_and_replay_verifiable(tmp_path):
    path = tmp_path / "echo.jsonl"
    journal = EchoJournal(path)
    journal.record("host.event", {"event": "ready", "value": 1})
    journal.record("host.event", {"event": "stopped", "value": 2})
    live_digest = journal.digest
    journal.close()

    replay = EchoJournal.verify(path)
    assert replay["entries"] == 2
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
