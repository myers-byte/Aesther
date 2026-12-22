"""Phase 1: opt-in record-only ECHO observer with an authenticated replay seal.

The observer never controls QEMU, host devices, cgroups, or guest workloads.
A keyed seal provides an independent integrity reference for replay verification.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

_ZERO_HASH = "0" * 64
_MAX_ENTRY_BYTES = 64 * 1024
_MAX_JOURNAL_BYTES = 128 * 1024 * 1024


def _canonical(value: dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _secret(value: str | None = None) -> bytes:
    raw = value if value is not None else os.environ.get("AETHER_ECHO_HMAC_KEY", "")
    key = raw.encode("utf-8")
    if len(key) < 32:
        raise ValueError("AETHER_ECHO_HMAC_KEY must contain at least 32 bytes")
    return key


class EchoJournal:
    """Append-only SHA-256 event chain authenticated by a separate HMAC seal.

    A missing/invalid seal or an observer error is a hard acceptance failure.
    """

    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seal_path = Path(str(self.path) + ".seal")
        self._key = _secret()
        self._lock = threading.Lock()
        self._seq = 0
        self._head = _ZERO_HASH
        self._failed = False
        self._failure_type = None
        self._fd = None
        if self.path.exists() or self.path.is_symlink() or self.seal_path.exists() or self.seal_path.is_symlink():
            raise ValueError("ECHO journal or authenticated seal already exists; rotate both before a new run")
        try:
            self._fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        except FileExistsError as error:
            raise ValueError("ECHO journal already exists; rotate it before starting a new run") from error

    def record(self, kind: str, fields: dict[str, Any] | None = None) -> str:
        with self._lock:
            if self._fd is None:
                raise OSError("ECHO journal is closed")
            body = {
                "seq": self._seq + 1,
                "monotonic_ns": time.monotonic_ns(),
                "kind": str(kind),
                "fields": fields or {},
                "previous": self._head,
            }
            encoded_body = _canonical(body)
            digest = hashlib.sha256(encoded_body).hexdigest()
            line = _canonical({**body, "digest": digest}) + b"\n"
            if len(line) > _MAX_ENTRY_BYTES:
                raise ValueError("ECHO journal event exceeds 64 KiB")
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

    def mark_failed(self, error: Exception) -> None:
        with self._lock:
            self._failed = True
            self._failure_type = type(error).__name__

    def close(self) -> None:
        with self._lock:
            if self._fd is None:
                return
            os.close(self._fd)
            self._fd = None
            seal_body = {
                "entries": self._seq,
                "head": self._head,
                "observer_active": not self._failed,
                "failure_type": self._failure_type,
            }
            signature = hmac.new(self._key, _canonical(seal_body), hashlib.sha256).hexdigest()
            payload = _canonical({**seal_body, "hmac": signature}) + b"\n"
            fd = os.open(self.seal_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                if os.write(fd, payload) != len(payload):
                    raise OSError("short ECHO seal write")
                os.fsync(fd)
            finally:
                os.close(fd)
            dir_fd = os.open(self.seal_path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)

    @staticmethod
    def verify(path: str | os.PathLike[str], key: str | None = None) -> dict[str, Any]:
        journal_path = Path(path)
        seal_path = Path(str(journal_path) + ".seal")
        secret = _secret(key)
        previous = _ZERO_HASH
        count = 0
        first_ns = None
        last_ns = None
        total_bytes = 0
        with journal_path.open("rb") as stream:
            for raw in stream:
                total_bytes += len(raw)
                if total_bytes > _MAX_JOURNAL_BYTES:
                    raise ValueError("ECHO journal exceeds the 128 MiB verification limit")
                if len(raw) > _MAX_ENTRY_BYTES or not raw.endswith(b"\n"):
                    raise ValueError("ECHO journal contains an oversized or truncated line")
                record = json.loads(raw)
                supplied = record.pop("digest", None)
                stamp = record.get("monotonic_ns")
                if (
                    record.get("seq") != count + 1
                    or record.get("previous") != previous
                    or type(stamp) is not int
                    or stamp <= 0
                    or (last_ns is not None and stamp < last_ns)
                ):
                    raise ValueError(f"ECHO sequence, timestamp or hash-chain mismatch at line {count + 1}")
                calculated = hashlib.sha256(_canonical(record)).hexdigest()
                if not isinstance(supplied, str) or not hmac.compare_digest(supplied, calculated):
                    raise ValueError(f"ECHO digest mismatch at line {count + 1}")
                if first_ns is None:
                    first_ns = stamp
                last_ns = stamp
                previous = calculated
                count += 1

        try:
            seal = json.loads(seal_path.read_text(encoding="ascii"))
        except (OSError, ValueError) as error:
            raise ValueError("ECHO authenticated seal is missing or invalid") from error
        signature = seal.pop("hmac", None)
        seal_body = {
            "entries": seal.get("entries"),
            "head": seal.get("head"),
            "observer_active": seal.get("observer_active"),
            "failure_type": seal.get("failure_type"),
        }
        expected = hmac.new(secret, _canonical(seal_body), hashlib.sha256).hexdigest()
        if (
            type(seal_body["entries"]) is not int
            or seal_body["entries"] != count
            or not isinstance(seal_body["head"], str)
            or seal_body["observer_active"] is not True
            or seal_body["failure_type"] is not None
            or not hmac.compare_digest(seal_body["head"], previous)
            or not isinstance(signature, str)
            or not hmac.compare_digest(signature, expected)
        ):
            raise ValueError("ECHO authenticated seal does not match the independently replayed journal")

        duration = 0.0 if first_ns is None or last_ns is None else max(0.0, (last_ns - first_ns) / 1_000_000_000)
        return {
            "entries": count,
            "live_digest": seal_body["head"],
            "digest": previous,
            "identical": True,
            "duration_seconds": duration,
        }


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
        except Exception as exc:
            self.echo_journal.mark_failed(exc)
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
