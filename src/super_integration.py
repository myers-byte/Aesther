"""SUPER: additive, observer-first synthetic runtime.

This module deliberately does not install hooks, alter host policy, execute realm
callbacks, or claim syscall isolation. ARM requires a separately supplied verifier
for an independently enforced sandbox. The default is fail-closed.
"""

from __future__ import annotations

import atexit
import hashlib
import hmac
import json
import os
import resource
import signal
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

STATE_DIR = Path(os.environ.get("SUPER_STATE_DIR", "/run/super"))
REQUIRED_SOAK_SECONDS = 86400


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


class Right(StrEnum):
    ADMIN = "admin"
    MEM = "mem"
    TIME = "time"
    FORK = "fork"
    SNAPSHOT = "snapshot"


_SECRET = os.urandom(32)


@dataclass(frozen=True)
class Capability:
    rights: frozenset[str]
    scope: str
    nonce: str
    signature: str

    @classmethod
    def mint(cls, rights, scope="*"):
        rights = frozenset(x.value if isinstance(x, Right) else str(x) for x in rights)
        nonce = uuid.uuid4().hex
        body = _canonical([sorted(rights), scope, nonce])
        return cls(rights, scope, nonce, hmac.new(_SECRET, body, hashlib.sha256).hexdigest())

    def valid(self):
        body = _canonical([sorted(self.rights), self.scope, self.nonce])
        expected = hmac.new(_SECRET, body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, self.signature)

    def allows(self, right, scope=None):
        right = right.value if isinstance(right, Right) else str(right)
        return self.valid() and right in self.rights and (scope is None or self.scope == "*" or self.scope == scope)

    def derive(self, rights, scope):
        if not self.valid():
            raise PermissionError("invalid capability")
        requested = {x.value if isinstance(x, Right) else str(x) for x in rights}
        if not requested.issubset(self.rights):
            raise PermissionError("capability attenuation cannot add rights")
        child_scope = str(scope)
        prefix = self.scope[:-1] if self.scope.endswith("*") else self.scope
        if self.scope != "*" and child_scope != self.scope and not child_scope.startswith(prefix):
            raise PermissionError("capability attenuation cannot broaden scope")
        return Capability.mint(requested, child_scope)


@dataclass
class Page:
    data: bytearray
    capability: Capability


@dataclass
class Realm:
    id: str
    capability: Capability
    parent_id: str | None = None
    memory: dict[str, Page] = field(default_factory=dict)
    provenance: list[str] = field(default_factory=list)

    def state_hash(self):
        payload = {
            "id": self.id,
            "parent_id": self.parent_id,
            "memory": {k: bytes(v.data).hex() for k, v in sorted(self.memory.items())},
        }
        return hashlib.sha256(_canonical(payload)).hexdigest()


class Journal:
    def __init__(self):
        self.entries = []
        self.head = "0" * 64

    def record(self, kind, payload):
        body = {"previous": self.head, "kind": kind, "payload": payload}
        digest = hashlib.sha256(_canonical(body)).hexdigest()
        self.entries.append({**body, "digest": digest})
        self.head = digest
        return digest

    def verify(self):
        previous = "0" * 64
        for entry in self.entries:
            body = {"previous": previous, "kind": entry["kind"], "payload": entry["payload"]}
            digest = hashlib.sha256(_canonical(body)).hexdigest()
            if not hmac.compare_digest(digest, entry["digest"]):
                return False
            previous = digest
        return hmac.compare_digest(previous, self.head)

    def replay(self):
        if not self.verify():
            raise RuntimeError("journal integrity failure")
        state = {}
        for entry in self.entries:
            kind, payload = entry["kind"], entry["payload"]
            if kind == "realm.create":
                state[payload["id"]] = {"memory": {}}
            elif kind == "mem.alloc":
                state[payload["realm"]]["memory"][payload["page"]] = bytearray(payload["size"])
            elif kind == "mem.write":
                page = state[payload["realm"]]["memory"][payload["page"]]
                raw = bytes.fromhex(payload["data"])
                page[payload["offset"] : payload["offset"] + len(raw)] = raw
        normalized = {
            rid: {pid: bytes(data).hex() for pid, data in sorted(value["memory"].items())}
            for rid, value in sorted(state.items())
        }
        return hashlib.sha256(_canonical(normalized)).hexdigest()


class Kernel:
    """Synthetic ABI only. It accepts data operations, never realm callables."""

    def __init__(self, max_realms=8, max_pages=256):
        self.max_realms = max_realms
        self.max_pages = max_pages
        self.realms = {}
        self.journal = Journal()
        self._next_realm = 1
        self._next_page = 1
        self.clock = 0.0

    def create_realm(self, issuer, rights, scope=None, parent=None):
        if not issuer.allows(Right.ADMIN):
            raise PermissionError("ADMIN required")
        if len(self.realms) >= self.max_realms:
            raise RuntimeError("realm budget exceeded")
        rid = f"realm-{self._next_realm:04d}"
        self._next_realm += 1
        cap = issuer.derive(rights, scope or (rid + "/*"))
        realm = Realm(rid, cap, parent.id if parent else None)
        if parent:
            realm.provenance = [*list(parent.provenance), parent.state_hash()]
        self.realms[rid] = realm
        self.journal.record("realm.create", {"id": rid})
        return realm

    def alloc(self, realm, size, scope=None):
        if not isinstance(size, int) or size <= 0 or size > 16 * 1024 * 1024:
            raise ValueError("invalid allocation size")
        scope = scope or realm.capability.scope
        if not realm.capability.allows(Right.MEM, scope):
            raise PermissionError("uncapped allocation denied")
        if len(realm.memory) >= self.max_pages:
            raise RuntimeError("page budget exceeded")
        pid = f"page-{self._next_page:08d}"
        self._next_page += 1
        realm.memory[pid] = Page(bytearray(size), realm.capability.derive([Right.MEM], realm.capability.scope))
        self.journal.record("mem.alloc", {"realm": realm.id, "page": pid, "size": size})
        return pid

    def write(self, realm, page_id, offset, data):
        page = realm.memory.get(page_id)
        if page is None:
            raise KeyError(page_id)
        if not page.capability.allows(Right.MEM, realm.capability.scope):
            raise PermissionError("page write denied")
        raw = bytes(data)
        if offset < 0 or offset + len(raw) > len(page.data):
            raise ValueError("write out of bounds")
        page.data[offset : offset + len(raw)] = raw
        self.journal.record("mem.write", {"realm": realm.id, "page": page_id, "offset": offset, "data": raw.hex()})

    def fork_realm(self, parent):
        if not parent.capability.allows(Right.FORK):
            raise PermissionError("FORK required")
        if len(self.realms) >= self.max_realms:
            raise RuntimeError("realm budget exceeded")
        rid = f"realm-{self._next_realm:04d}"
        self._next_realm += 1
        parent_prefix = (
            parent.capability.scope[:-1] if parent.capability.scope.endswith("*") else parent.capability.scope + "/"
        )
        child_scope = parent_prefix + "fork-" + rid + "/*"
        child_cap = parent.capability.derive([Right.MEM, Right.TIME, Right.FORK], child_scope)
        child = Realm(rid, child_cap, parent.id, provenance=[*list(parent.provenance), parent.state_hash()])
        self.realms[rid] = child
        self.journal.record("realm.create", {"id": rid})
        return child

    def live_state_hash(self):
        state = {
            rid: {pid: bytes(page.data).hex() for pid, page in sorted(r.memory.items())}
            for rid, r in sorted(self.realms.items())
        }
        return hashlib.sha256(_canonical(state)).hexdigest()


class ProvenanceChain:
    def __init__(self):
        self.nodes = {}
        self.heads = {}

    def append(self, realm_id, parent_hash, kind):
        body = {"realm": realm_id, "parent": parent_hash, "kind": kind}
        digest = hashlib.sha256(_canonical(body)).hexdigest()
        self.nodes[digest] = body
        self.heads[realm_id] = digest
        return digest

    def verify(self, realm_id):
        """Verify every provenance node by recomputing its content hash and links."""
        head = self.heads.get(realm_id)
        if head is None:
            return False
        seen = set()
        while head is not None:
            if head in seen:
                return False
            seen.add(head)
            body = self.nodes.get(head)
            if not isinstance(body, dict):
                return False
            if set(body) != {"realm", "parent", "kind"}:
                return False
            if not isinstance(body["realm"], str) or not body["realm"]:
                return False
            if not isinstance(body["kind"], str) or not body["kind"]:
                return False
            parent = body["parent"]
            if parent is not None and (not isinstance(parent, str) or len(parent) != 64):
                return False
            digest = hashlib.sha256(_canonical(body)).hexdigest()
            if not hmac.compare_digest(digest, head):
                return False
            head = parent
        return True

    def common_ancestor(self, a, b):
        # Never traverse an unverified or dangling chain.
        if not self.verify(a) or not self.verify(b):
            return None

        def ancestors(rid):
            result, head = [], self.heads.get(rid)
            while head is not None:
                result.append(head)
                head = self.nodes[head]["parent"]
            return result

        bset = set(ancestors(b))
        return next((h for h in ancestors(a) if h in bset), None)


class RealmManager:
    def __init__(self, kernel, chain):
        self.kernel, self.chain = kernel, chain

    def register_root(self, realm):
        self.chain.append(realm.id, None, "root")

    def fork(self, realm):
        if not realm.capability.allows(Right.FORK):
            raise PermissionError("FORK required")
        if not self.chain.verify(realm.id):
            raise RuntimeError("parent provenance invalid")
        child = self.kernel.fork_realm(realm)
        for _old_id, page in sorted(realm.memory.items()):
            new_id = self.kernel.alloc(child, len(page.data))
            self.kernel.write(child, new_id, 0, page.data)
        parent_head = self.chain.heads[realm.id]
        self.chain.append(child.id, parent_head, "fork")
        child.provenance = [*list(realm.provenance), realm.state_hash()]
        return child


class TimeMarket:
    def __init__(self, kernel, pool=1000):
        self.kernel, self.pool = kernel, pool
        self.bids = []

    def donate(self, realm, slices):
        if not realm.capability.allows(Right.TIME) or slices < 0:
            raise PermissionError("TIME capability required")
        self.pool += slices
        self.kernel.journal.record("time.donate", {"realm": realm.id, "slices": slices})

    def bid(self, realm, slices, priority=0):
        if not realm.capability.allows(Right.TIME) or slices < 0 or priority < 0:
            raise PermissionError("valid TIME capability and bid required")
        self.bids.append((priority, realm.id, slices))

    def clear(self):
        grants = []
        for _priority, realm_id, slices in sorted(self.bids, key=lambda x: (-x[0], x[1])):
            if slices <= self.pool:
                self.pool -= slices
                grants.append((realm_id, slices))
                self.kernel.journal.record("time.grant", {"realm": realm_id, "slices": slices})
        self.bids.clear()
        return grants


@dataclass
class Budget:
    rss_mb: float = 128.0
    cpu_pct: float = 2.0
    sample_interval: float = 1.0


class Observer:
    def __init__(self, budget, write_audit: Callable[[], bool] | None):
        self.budget = budget
        self.write_audit = write_audit
        self.samples = 0
        self.violations = []
        self._cpu_start = time.process_time()
        self._wall_start = time.monotonic()

    def sample(self):
        self.samples += 1
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_mb = rss / (1024 if os.name != "darwin" else 1024 * 1024)
        now_cpu, now_wall = time.process_time(), time.monotonic()
        elapsed = max(now_wall - self._wall_start, 1e-9)
        cpu_pct = 100.0 * (now_cpu - self._cpu_start) / elapsed
        if rss_mb >= self.budget.rss_mb:
            self.violations.append(f"RSS {rss_mb:.2f}MB >= {self.budget.rss_mb:.2f}MB")
        if cpu_pct >= self.budget.cpu_pct:
            self.violations.append(f"CPU {cpu_pct:.2f}% >= {self.budget.cpu_pct:.2f}%")
        if self.write_audit is None or self.write_audit() is not True:
            self.violations.append("filesystem write confinement not independently verified")
        return {"rss_mb": rss_mb, "cpu_pct": cpu_pct, "samples": self.samples, "violations": list(self.violations)}


class SUPER:
    """Observer-first coordinator. ARM is unavailable without external isolation proof."""

    def __init__(self, budget=None, state_dir=None, write_audit=None, isolation_verifier=None):
        self.state_dir = Path(state_dir or os.environ.get("SUPER_STATE_DIR", STATE_DIR)).expanduser()
        if self.state_dir.is_symlink():
            raise RuntimeError("SUPER state directory must not be a symlink")
        self.state_dir = self.state_dir.absolute()
        if self.state_dir == Path(self.state_dir.anchor):
            raise RuntimeError("SUPER state directory cannot be a filesystem root")
        self.budget = budget or Budget()
        self.observer = Observer(self.budget, write_audit)
        self.kernel = Kernel()
        self.chain = ProvenanceChain()
        self.realms = RealmManager(self.kernel, self.chain)
        self.market = TimeMarket(self.kernel)
        self.isolation_verifier = isolation_verifier
        self.mode = "observer"
        self.soak_passed = False
        self._soak_completed_at = None
        self._soak_started_at = None
        self._stop = False
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        state_stat = self.state_dir.stat()
        if not self.state_dir.is_dir() or state_stat.st_uid != os.geteuid() or state_stat.st_mode & 0o022:
            raise RuntimeError("SUPER state directory must be owned by this user and not group/world writable")
        self._owner_token = uuid.uuid4().hex
        self._owner_marker = self.state_dir / ".super-owner"
        if any(self.state_dir.iterdir()):
            raise RuntimeError("SUPER state directory is not empty; refusing to claim or delete existing data")
        fd = os.open(self._owner_marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as marker:
            marker.write(self._owner_token)
        (self.state_dir / "super.pid").write_text(str(os.getpid()), encoding="ascii")
        self._closed = False
        atexit.register(self.shutdown)

    def _persist(self, payload):
        if self._closed or self._owner_marker.is_symlink() or not self._owner_marker.is_file():
            raise RuntimeError("SUPER no longer owns its state directory")
        if self._owner_marker.read_text(encoding="ascii") != self._owner_token:
            raise RuntimeError("SUPER state ownership marker changed")
        target = self.state_dir / "status.json"
        temp = self.state_dir / (".status." + self._owner_token + ".tmp")
        temp.write_bytes(_canonical(payload))
        os.replace(temp, target)

    def boot_observer(self, soak_seconds=REQUIRED_SOAK_SECONDS, sample_interval=None):
        if soak_seconds < 0:
            raise ValueError("soak_seconds must be non-negative")
        interval = sample_interval or self.budget.sample_interval
        if interval <= 0:
            raise ValueError("sample_interval must be positive")
        start = time.monotonic()
        self._soak_started_at = start
        while not self._stop and time.monotonic() - start < soak_seconds:
            if os.environ.get("SUPER_KILL", "0") == "1":
                return self.shutdown()
            report = self.observer.sample()
            self._persist({"mode": "observer", "report": report})
            if report["violations"]:
                self.mode = "halted"
                return self.status()
            remaining = soak_seconds - (time.monotonic() - start)
            if remaining > 0:
                time.sleep(min(interval, remaining))
        report = self.observer.sample()
        elapsed = time.monotonic() - start
        self.soak_passed = (
            not report["violations"] and soak_seconds >= REQUIRED_SOAK_SECONDS and elapsed >= REQUIRED_SOAK_SECONDS
        )
        if self.soak_passed:
            self._soak_completed_at = time.monotonic()
        self._persist({"mode": self.mode, "report": report, "soak_passed": self.soak_passed})
        return self.status()

    def arm(self):
        if (
            not self.soak_passed
            or self._soak_completed_at is None
            or self._soak_started_at is None
            or self._soak_completed_at - self._soak_started_at < REQUIRED_SOAK_SECONDS
        ):
            raise PermissionError("ARM blocked: independently observed 24h soak has not passed")
        if self.isolation_verifier is None or self.isolation_verifier() is not True:
            raise PermissionError("ARM blocked: independent syscall/filesystem isolation proof absent")
        if self.observer.write_audit is None:
            raise PermissionError("ARM blocked: external filesystem write audit absent")
        self.mode = "armed"
        self._persist({"mode": self.mode})
        return self.status()

    def status(self):
        return {
            "mode": self.mode,
            "soak_passed": self.soak_passed,
            "observer": self.observer.sample()
            if False
            else {"samples": self.observer.samples, "violations": list(self.observer.violations)},
            "state_dir": str(self.state_dir),
        }

    def shutdown(self):
        self._stop = True
        self.mode = "halted"
        if (
            not self._closed
            and not self.state_dir.is_symlink()
            and not self._owner_marker.is_symlink()
            and self._owner_marker.is_file()
        ):
            try:
                owns_state = self._owner_marker.read_text(encoding="ascii") == self._owner_token
            except OSError:
                owns_state = False
            if owns_state:
                for name in ("super.pid", "status.json", ".status." + self._owner_token + ".tmp"):
                    candidate = self.state_dir / name
                    try:
                        if candidate.is_file() and not candidate.is_symlink():
                            candidate.unlink()
                    except FileNotFoundError:
                        pass
                self._owner_marker.unlink(missing_ok=True)
                try:
                    self.state_dir.rmdir()
                except OSError:
                    # Preserve any file not created by this SUPER instance.
                    pass
        self._closed = True
        return {"mode": self.mode, "state_dir_cleared": not self.state_dir.exists()}

    def check_kill_switch(self):
        if os.environ.get("SUPER_KILL", "0") == "1":
            return self.shutdown()
        return {"mode": self.mode, "state_dir_cleared": False}


def main():
    supervisor = SUPER()

    def terminate(signum, _frame):
        supervisor.shutdown()
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    if os.environ.get("SUPER_KILL", "0") == "1":
        supervisor.shutdown()
        return 0
    duration = int(os.environ.get("SUPER_SOAK_SECONDS", "86400"))
    result = supervisor.boot_observer(soak_seconds=duration)
    return 0 if result.get("soak_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
