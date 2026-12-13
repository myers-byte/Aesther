"""Phase 1: record-only shadow observer for the existing Aesther HTTP event loop.

This module never controls QEMU, host devices, cgroups, or guest workloads. The
observer is opt-in and deliberately fails open: journal errors disable only the
observer, never the existing VM control plane.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

_ZERO_HASH = "0" * 64


def _canonical(value: dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


class EchoJournal:
    """Append-only SHA-256 hash-chained event journal; no event replay side effects."""

    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._seq = 0
        self._head = _ZERO_HASH
        self._fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        # Refuse to append to an invalid or non-empty journal without first
        # validating its chain. This prevents silently extending corrupted data.
        if self.path.stat().st_size:
            os.close(self._fd)
            raise ValueError("ECHO journal already exists; rotate it before starting a new run")

    def record(self, kind: str, fields: dict[str, Any] | None = None) -> str:
        with self._lock:
            body = {"seq": self._seq + 1, "kind": str(kind), "fields": fields or {}, "previous": self._head}
            digest = hashlib.sha256(_canonical(body)).hexdigest()
            line = _canonical({**body, "digest": digest}) + b"\n"
            written = os.write(self._fd, line)
            if written != len(line):
                raise OSError("short ECHO journal write")
            os.fsync(self._fd)
            self._seq += 1
            self._head = digest
            return digest

    @property
    def digest(self) -> str:
        return self._head

    def close(self) -> None:
        with self._lock:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None

    @staticmethod
    def verify(path: str | os.PathLike[str]) -> dict[str, Any]:
        previous = _ZERO_HASH
        count = 0
        recorded_head = _ZERO_HASH
        with Path(path).open("rb") as stream:
            for raw in stream:
                if not raw.endswith(b"\n"):
                    raise ValueError(f"truncated ECHO journal line {count + 1}")
                record = json.loads(raw)
                supplied = record.pop("digest", None)
                if record.get("seq") != count + 1 or record.get("previous") != previous:
                    raise ValueError(f"ECHO sequence/hash-chain mismatch at line {count + 1}")
                calculated = hashlib.sha256(_canonical(record)).hexdigest()
                if not isinstance(supplied, str) or not hmac.compare_digest(supplied, calculated):
                    raise ValueError(f"ECHO digest mismatch at line {count + 1}")
                previous = calculated
                recorded_head = supplied
                count += 1
        identical = hmac.compare_digest(recorded_head, previous)
        return {"entries": count, "live_digest": recorded_head, "digest": previous, "identical": identical}


class EchoHTTPServer(ThreadingHTTPServer):
    """Shadow-only server wrapper. Observations cannot change request outcomes."""

    def __init__(self, server_address, RequestHandlerClass, *, journal: EchoJournal, **kwargs):
        self.echo_journal = journal
        self._echo_active = True
        super().__init__(server_address, RequestHandlerClass, **kwargs)
        self._observe("server.started", {"address": str(self.server_address)})

    def _observe(self, kind: str, fields: dict[str, Any] | None = None) -> None:
        if not self._echo_active:
            return
        try:
            self.echo_journal.record(kind, fields)
        except Exception as exc:  # shadow observer must never break the host loop
            self._echo_active = False
            import sys
            print(f"ECHO_SHADOW_DISABLED: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    def process_request(self, request, client_address):
        self._observe("request.accepted", {"peer_family": "ipv4" if len(client_address) == 2 else "other"})
        return super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        self._observe("request.dispatch", {})
        try:
            return super().process_request_thread(request, client_address)
        except Exception as exc:
            self._observe("request.worker_error", {"error_type": type(exc).__name__})
            raise
        finally:
            self._observe("request.worker_finished", {})

    def server_close(self):
        self._observe("server.stopping", {})
        try:
            return super().server_close()
        finally:
            self.echo_journal.close()
