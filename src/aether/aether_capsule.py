"""STRATUM capsule runtime, FABRIC reconciliation and ECHO adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .aether_core import (
    R_COMPUTE,
    Capability,
    Hydra,
    Lane,
    ResourceError,
)

_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_MAX_GENOME_BYTES = 64 * 1024


@dataclass(frozen=True)
class Genome:
    name: str
    version: str = "0.1.0"
    lanes: dict[str, int] = field(default_factory=dict)
    memory_mb: int = 512
    capabilities: tuple[str, ...] = ()
    entry: str = "main"
    intent: str = ""
    safety: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.name, str) or not _NAME.fullmatch(self.name):
            raise ValueError("genome name must be a lowercase DNS-style identifier")
        if not isinstance(self.version, str) or len(self.version) > 32:
            raise ValueError("invalid genome version")
        if type(self.memory_mb) is not int or not 16 <= self.memory_mb <= 262144:
            raise ValueError("memory_mb must be from 16 to 262144")
        if not isinstance(self.lanes, dict) or len(self.lanes) > len(Lane):
            raise ValueError("invalid lane map")
        for lane, units in self.lanes.items():
            Lane(lane)
            if type(units) is not int or not 1 <= units <= 1_000_000:
                raise ValueError("lane units must be positive bounded integers")
        if not isinstance(self.capabilities, (list, tuple)) or len(self.capabilities) > 64:
            raise ValueError("invalid capability list")
        if not all(isinstance(x, str) and 0 < len(x) <= 64 for x in self.capabilities):
            raise ValueError("invalid capability name")
        if not isinstance(self.entry, str) or not _NAME.fullmatch(self.entry):
            raise ValueError("entry must be a registered entrypoint name")
        if not isinstance(self.intent, str) or len(self.intent) > 2048:
            raise ValueError("intent is too long")
        if not isinstance(self.safety, dict) or not isinstance(self.env, dict):
            raise ValueError("safety and env must be objects")
        if len(json.dumps(self.env, default=str)) > 8192:
            raise ValueError("genome environment is too large")

    def to_dict(self):
        return {
            "name": self.name,
            "version": self.version,
            "lanes": dict(self.lanes),
            "memory_mb": self.memory_mb,
            "capabilities": list(self.capabilities),
            "entry": self.entry,
            "intent": self.intent,
            "safety": self.safety,
            "env": self.env,
        }

    def digest(self):
        raw = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        return hashlib.sha256(raw).hexdigest()

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data) - {
            "name",
            "version",
            "lanes",
            "memory_mb",
            "capabilities",
            "entry",
            "intent",
            "safety",
            "env",
        }:
            raise ValueError("invalid genome document fields")
        return cls(**data)

    @classmethod
    def from_agen(cls, path):
        path = Path(path)
        raw = path.read_bytes()
        if len(raw) > _MAX_GENOME_BYTES:
            raise ValueError(".agen document exceeds 64 KiB")
        return cls.from_dict(json.loads(raw))

    def write_agen(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), sort_keys=True, indent=2).encode("utf-8")
        if len(payload) > _MAX_GENOME_BYTES:
            raise ValueError(".agen document exceeds 64 KiB")
        # Exclusive create prevents silently replacing an existing genome.
        fd = path.open("xb")
        try:
            fd.write(payload)
            fd.flush()
        finally:
            fd.close()


class CapsuleContext:
    def __init__(self, capsule):
        self.capsule = capsule
        self.kernel = capsule.runtime.kernel
        self.mesh = self.kernel.mesh
        self.clock = self.kernel.clock

    def log(self, message):
        if not isinstance(message, str) or len(message) > 2048:
            raise ValueError("capsule log message must be <=2048 characters")
        self.capsule.log.append((self.clock.now(), message))

    def emit(self, event, payload=None):
        if not self.capsule.cap.allows("net.egress", self.capsule.genome.name):
            raise PermissionError("net.egress capability required to emit events")
        if self.capsule.runtime.echo is not None:
            self.capsule.runtime.echo.emit(event, payload)
        else:
            self.kernel.emit(event, payload)

    def now(self):
        return self.clock.now()


@dataclass
class Capsule:
    genome: Genome
    cap: Capability
    runtime: CapsuleRuntime
    state: str = "created"
    task_id: int | None = None
    task: object | None = None
    log: deque = field(default_factory=lambda: deque(maxlen=500))

    @property
    def id(self):
        return self.genome.digest()

    def start(self):
        if self.state != "created":
            raise RuntimeError("capsule can only start once")
        entry = self.runtime.entrypoints.get(self.genome.entry)
        if entry is None:
            raise ValueError("genome entrypoint is not registered")
        if not self.cap.allows(R_COMPUTE, self.genome.name):
            raise PermissionError("capsule compute capability denied")
        lane, units = next(iter(self.genome.lanes.items()), (Lane.SCALAR.value, 1))
        ctx = CapsuleContext(self)

        def task_body(_task):
            yield from entry(ctx)

        task = self.runtime.kernel.spawn(task_body, self.cap, Lane(lane), units, name=self.genome.name)
        self.task_id = task.id
        self.task = task
        self.state = "running"
        return self

    def stop(self):
        if self.task_id is not None and self.state == "running":
            self.runtime.kernel.cancel(self.task_id)
        self.state = "stopped"


class CapsuleRuntime:
    def __init__(self, kernel: Hydra, capability_issuer=None):
        self.kernel = kernel
        self.capability_issuer = capability_issuer or self._default_capability_issuer
        self.registry: dict[str, Genome] = {}
        self.entrypoints: dict[str, Callable] = {}
        self.capsules: dict[str, Capsule] = {}
        self.echo = None
        self._lock = threading.RLock()

    @staticmethod
    def _default_capability_issuer(genome):
        requested = set(genome.capabilities)
        if R_COMPUTE not in requested:
            raise PermissionError("genome must explicitly request compute")
        if requested - {R_COMPUTE}:
            raise PermissionError("elevated genome rights require a trusted in-process capability issuer")
        return Capability.mint({R_COMPUTE}, scope=genome.name)

    def register_entrypoint(self, name: str, fn: Callable):
        if not isinstance(name, str) or not _NAME.fullmatch(name) or not callable(fn):
            raise ValueError("invalid registered entrypoint")
        self.entrypoints[name] = fn

    def register(self, genome: Genome):
        if genome.entry not in self.entrypoints:
            raise ValueError("genome references an unregistered entrypoint")
        self.registry[genome.name] = genome

    def deploy(self, genome: Genome, cap: Capability | None = None):
        with self._lock:
            if genome.entry not in self.entrypoints:
                raise ValueError("genome references an unregistered entrypoint")
            cap = cap or self.capability_issuer(genome)
            if not cap.allows(R_COMPUTE, genome.name):
                raise PermissionError("compute capability required for capsule deployment")
            capsule = Capsule(genome, cap, self)
            key = capsule.id
            if key in self.capsules and self.capsules[key].state == "running":
                raise ValueError("this content-addressed genome is already running")
            self.capsules[key] = capsule
            try:
                return capsule.start()
            except Exception:
                self.capsules.pop(key, None)
                raise

    def stop(self, name):
        stopped = []
        for capsule in self.capsules.values():
            if capsule.genome.name == name and capsule.state == "running":
                capsule.stop()
                stopped.append(capsule.id)
        return stopped

    def list(self):
        rows = []
        for capsule in self.capsules.values():
            finished = capsule.task is not None and capsule.task.state in {"done", "failed", "cancelled"}
            if capsule.state == "running" and finished:
                capsule.state = capsule.task.state
            rows.append(
                {
                    "id": capsule.id,
                    "name": capsule.genome.name,
                    "state": capsule.state,
                    "task_id": capsule.task_id,
                    "intent": capsule.genome.intent,
                }
            )
        return rows


class Partition:
    def __init__(self, name: str, quota: dict[str, int]):
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError("invalid partition name")
        self.name, self.quota, self.used = name, {}, {}
        for lane, units in quota.items():
            Lane(lane)
            if type(units) is not int or units < 0:
                raise ValueError("partition quota must be non-negative")
            self.quota[lane] = units
            self.used[lane] = 0

    def admits(self, genome: Genome):
        return all(self.used.get(lane, 0) + units <= self.quota.get(lane, 0) for lane, units in genome.lanes.items())

    def reserve(self, genome: Genome):
        if not self.admits(genome):
            raise ResourceError("partition quota exceeded")
        for lane, units in genome.lanes.items():
            self.used[lane] = self.used.get(lane, 0) + units

    def release(self, genome: Genome):
        for lane, units in genome.lanes.items():
            self.used[lane] = max(0, self.used.get(lane, 0) - units)


class Fabric:
    """Desired-state reconciler; no host mutation or implicit privilege escalation."""

    def __init__(self, runtime: CapsuleRuntime):
        self.runtime = runtime
        self.desired: dict[str, Genome] = {}
        self.partitions: dict[str, Partition] = {}
        self.desired_partitions: dict[str, str] = {}
        self.log = deque(maxlen=2000)
        self.reconcile_count = 0

    def declare(self, genome: Genome, partition: str | None = None):
        if genome.entry not in self.runtime.entrypoints:
            raise ValueError("entrypoint must be registered before declaration")
        if partition is not None and partition not in self.partitions:
            raise ValueError("unknown FABRIC partition")
        if partition is not None and not self.partitions[partition].admits(genome):
            raise ResourceError("FABRIC partition quota exceeded")
        previous = self.desired_partitions.pop(genome.name, None)
        if previous is not None:
            self.partitions[previous].release(self.desired[genome.name])
        if partition is not None:
            self.partitions[partition].reserve(genome)
            self.desired_partitions[genome.name] = partition
        self.desired[genome.name] = genome
        self.log.append(("declare", genome.name, genome.digest(), partition))

    def undeclare(self, name):
        genome = self.desired.pop(name, None)
        partition = self.desired_partitions.pop(name, None)
        if genome is not None and partition is not None:
            self.partitions[partition].release(genome)
        stopped = self.runtime.stop(name)
        self.log.append(("undeclare", name, stopped))

    def partition(self, name, quota):
        if name in self.partitions:
            raise ValueError("partition already exists")
        part = Partition(name, quota)
        self.partitions[name] = part
        return part

    def reconcile(self):
        self.reconcile_count += 1
        live_names = {x["name"] for x in self.runtime.list() if x["state"] == "running"}
        deployed, deferred = [], []
        for name, genome in list(self.desired.items()):
            if name in live_names:
                continue
            try:
                capsule = self.runtime.deploy(genome)
                deployed.append(capsule.id)
                self.log.append(("deploy", name, capsule.id))
            except (ResourceError, PermissionError, ValueError) as error:
                deferred.append({"name": name, "reason": type(error).__name__})
                self.log.append(("defer", name, type(error).__name__))
        return {"deployed": deployed, "deferred": deferred, "reconcile_count": self.reconcile_count}

    def status(self):
        return {
            "desired": sorted(self.desired),
            "partitions": sorted(self.partitions),
            "reconcile_count": self.reconcile_count,
            "capsules": self.runtime.list(),
            "desired_partitions": dict(self.desired_partitions),
        }


class DeterministicEcho:
    """Hash-chained virtual-time input/step log with deterministic scheduler replay.

    Replay requires an identically initialized runtime and deterministic task code.
    External I/O, randomness and wall-clock effects must be supplied as recorded inputs.
    """

    def __init__(self, clock, adapter=None, max_entries=100000):
        self.clock, self.adapter = clock, adapter
        self.max_entries = max_entries
        self.entries = []
        self.head = "0" * 64
        self.observer_error = None

    def record(self, kind, payload):
        if len(self.entries) >= self.max_entries:
            raise RuntimeError("ECHO deterministic journal capacity reached")
        body = {
            "seq": len(self.entries) + 1,
            "virtual_time": self.clock.now(),
            "kind": str(kind),
            "payload": payload,
            "previous": self.head,
        }
        encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode(
            "ascii"
        )
        if len(encoded) > 65536:
            raise ValueError("ECHO event exceeds 64 KiB")
        digest = hashlib.sha256(encoded).hexdigest()
        entry = {**body, "digest": digest}
        self.entries.append(entry)
        self.head = digest
        if self.adapter is not None and self.observer_error is None:
            try:
                self.adapter.record(self.clock.now(), kind, payload)
            except Exception as error:
                self.observer_error = type(error).__name__
        return digest

    def verify(self):
        previous = "0" * 64
        for index, entry in enumerate(self.entries, 1):
            body = {key: value for key, value in entry.items() if key != "digest"}
            if body.get("seq") != index or body.get("previous") != previous:
                raise ValueError("ECHO sequence or chain mismatch")
            encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
            digest = hashlib.sha256(encoded).hexdigest()
            if not hmac.compare_digest(str(entry.get("digest", "")), digest):
                raise ValueError("ECHO digest mismatch")
            previous = digest
        return {
            "entries": len(self.entries),
            "digest": previous,
            "identical": previous == self.head,
            "durable_observer_error": self.observer_error,
        }

    def emit(self, event, payload=None):
        self.record("event.emit", {"event": event, "payload": payload})
        return self._kernel.emit(event, payload)

    def bind_kernel(self, kernel):
        self._kernel = kernel

    def replay_into(self, target_runtime):
        self.verify()
        replayed = 0
        for entry in self.entries:
            if abs(target_runtime.clock.now() - entry["virtual_time"]) > 1e-9:
                raise RuntimeError("ECHO replay virtual clock diverged at sequence {}".format(entry["seq"]))
            kind, payload = entry["kind"], entry["payload"]
            if kind == "clock.advance":
                target_runtime.clock.advance(payload["duration"])
            elif kind == "event.emit":
                target_runtime.kernel.emit(payload["event"], payload.get("payload"))
            elif kind == "scheduler.step":
                actual = target_runtime.kernel.step(max_tasks=payload["max_tasks"])
                if actual != payload["ran"]:
                    raise RuntimeError("ECHO replay diverged at scheduler step {}".format(entry["seq"]))
            elif kind.startswith("audit."):
                pass
            else:
                raise ValueError("unsupported ECHO replay record: " + kind)
            replayed += 1
        return {"replayed": replayed, "digest": self.head, "identical": True}


class EchoAdapter:
    """Bridge deterministic-runtime events into the existing authenticated ECHO journal."""

    def __init__(self, journal):
        if not callable(getattr(journal, "record", None)):
            raise TypeError("journal must implement record(kind, fields)")
        self.journal = journal

    def record(self, timestamp, kind, payload):
        return self.journal.record("native." + str(kind), {"virtual_time": timestamp, "payload": payload})
