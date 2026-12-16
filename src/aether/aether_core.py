"""Capability-checked cooperative runtime and typed compute mesh.

This is an in-process guest runtime, not a hardware microkernel. Host scheduling,
cgroups, device assignment and hypervisor authority remain with Aesther's existing
execution backends.
"""
from __future__ import annotations

import hashlib
import hmac
import heapq
import os
import secrets
import threading
from collections import defaultdict, deque
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Generator

R_COMPUTE = "compute"
R_MEMORY = "memory"
R_NET_EGRESS = "net.egress"
R_NET_INGRESS = "net.ingress"
R_STORAGE = "storage"
R_MODEL_LOAD = "model.load"
R_MODEL_TRAIN = "model.train"
R_REALTIME = "realtime"
R_SELF_FORK = "self.fork"
R_SELF_MERGE = "self.merge"
R_ENCLAVE = "enclave"
R_AUDIT = "audit"


class Capability:
    """Process-local MAC capability. Never deserialize or accept one from a client."""
    __slots__ = ("rights", "scope", "nonce", "_mac")
    _key = secrets.token_bytes(32)

    def __init__(self, rights: frozenset[str], scope: str, nonce: str, mac: str):
        self.rights, self.scope, self.nonce, self._mac = rights, scope, nonce, mac

    @classmethod
    def mint(cls, rights, scope: str = "*") -> "Capability":
        rights = frozenset(rights)
        if not all(isinstance(r, str) and r and len(r) <= 64 for r in rights):
            raise ValueError("capability rights must be non-empty strings")
        if not isinstance(scope, str) or not scope or len(scope) > 256:
            raise ValueError("invalid capability scope")
        nonce = secrets.token_hex(16)
        body = cls._body(rights, scope, nonce)
        mac = hmac.new(cls._key, body, hashlib.sha256).hexdigest()
        return cls(rights, scope, nonce, mac)

    @staticmethod
    def _body(rights, scope, nonce):
        return ("\n".join(sorted(rights)) + "\n" + scope + "\n" + nonce).encode()

    def valid(self) -> bool:
        expected = hmac.new(self._key, self._body(self.rights, self.scope, self.nonce),
                            hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, self._mac)

    def allows(self, right: str, scope: str | None = None) -> bool:
        return self.valid() and right in self.rights and (
            scope is None or self.scope == "*" or self.scope == scope
        )

    def derive(self, rights, scope: str) -> "Capability":
        if not self.valid():
            raise PermissionError("invalid capability")
        if self.scope != "*" and scope != self.scope:
            raise PermissionError("capability scope cannot be widened")
        requested = frozenset(rights)
        if not requested.issubset(self.rights):
            raise PermissionError("capability rights cannot be widened")
        return self.mint(requested, scope)


class Lane(str, Enum):
    SCALAR = "scalar"
    VECTOR = "vector"
    TENSOR = "tensor"
    CRYPTO = "crypto"
    REALTIME = "realtime"
    PRECISION = "precision"
    IO = "io"


DEFAULT_TOPOLOGY = {
    Lane.SCALAR: 128, Lane.VECTOR: 256, Lane.TENSOR: 1024,
    Lane.CRYPTO: 64, Lane.REALTIME: 64, Lane.PRECISION: 128, Lane.IO: 64,
}


class ResourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class Lease:
    id: str
    lane: Lane
    units: int
    owner: str
    issued_at: float


class Clock:
    def __init__(self, initial: float = 0.0):
        self._time = float(initial)
        if self._time < 0:
            raise ValueError("clock cannot start before zero")

    def now(self) -> float:
        return self._time

    def advance(self, dt: float) -> None:
        if isinstance(dt, bool) or not isinstance(dt, (int, float)) or dt < 0:
            raise ValueError("clock advance must be non-negative")
        self._time += float(dt)


class ComputeMesh:
    def __init__(self, topology=None, clock: Clock | None = None):
        topology = topology or DEFAULT_TOPOLOGY
        self._lock = threading.RLock()
        self.pools = {}
        for lane, units in topology.items():
            lane = Lane(lane)
            if type(units) is not int or units < 0:
                raise ValueError("lane capacity must be a non-negative integer")
            self.pools[lane] = [units, 0]
        self.leases: dict[str, Lease] = {}
        self.clock = clock or Clock()
        self.history = deque(maxlen=10000)

    def allocate(self, lane: Lane, units: int, owner: str) -> Lease:
        if not isinstance(lane, Lane) or lane not in self.pools:
            raise ResourceError("unknown compute lane")
        if type(units) is not int or units < 1 or units > 1_000_000:
            raise ResourceError("lease units must be a positive bounded integer")
        if not isinstance(owner, str) or not owner or len(owner) > 128:
            raise ResourceError("invalid lease owner")
        with self._lock:
            total, used = self.pools[lane]
            if total - used < units:
                raise ResourceError(f"{lane.value}: need {units}, free {total-used}")
            lease = Lease(secrets.token_hex(8), lane, units, owner, self.clock.now())
            self.pools[lane][1] += units
            self.leases[lease.id] = lease
            self.history.append(("allocate", lease.id, lane.value, units, owner))
            return lease

    def release(self, lease: Lease) -> bool:
        with self._lock:
            current = self.leases.pop(lease.id, None)
            if current is None:
                return False
            total, used = self.pools[current.lane]
            self.pools[current.lane][1] = used - current.units
            self.history.append(("release", current.id, current.lane.value,
                                 current.units, current.owner))
            return True

    def resplit(self, topology: dict[Lane, int]) -> None:
        with self._lock:
            proposed = dict(self.pools)
            for lane, capacity in topology.items():
                lane = Lane(lane)
                if type(capacity) is not int or capacity < self.pools[lane][1]:
                    raise ResourceError(f"cannot shrink {lane.value} below active leases")
                proposed[lane] = [capacity, self.pools[lane][1]]
            self.pools = proposed

    def telemetry(self):
        with self._lock:
            return {lane.value: {"total": total, "used": used, "free": total-used}
                    for lane, (total, used) in self.pools.items()}

    def utilization(self):
        tel = self.telemetry()
        total = sum(x["total"] for x in tel.values())
        used = sum(x["used"] for x in tel.values())
        return used / total if total else 0.0


@dataclass(frozen=True)
class Yield:
    pass


@dataclass(frozen=True)
class Sleep:
    duration: float


@dataclass(frozen=True)
class Await:
    event: str


@dataclass(frozen=True)
class Done:
    value: Any = None


@dataclass(frozen=True)
class SpawnReq:
    fn: Callable
    cap: Capability
    lane: Lane = Lane.SCALAR
    units: int = 1
    priority: int = 0
    name: str | None = None


def yield_now(): return Yield()
def sleep(duration): return Sleep(duration)
def await_event(name): return Await(name)
def done(value=None): return Done(value)


@dataclass
class Task:
    id: int
    name: str
    gen: Generator
    cap: Capability
    lane: Lane
    units: int
    priority: int
    state: str = "ready"
    wake_at: float = 0.0
    lease: Lease | None = None
    result: Any = None
    error: str | None = None


class Hydra:
    """Bounded cooperative scheduler. Capability checks precede lease allocation."""
    def __init__(self, mesh: ComputeMesh, clock: Clock | None = None):
        self.mesh, self.clock = mesh, clock or mesh.clock
        self.tasks: dict[int, Task] = {}
        self.ready = []
        self.waiters = defaultdict(list)
        self.trace = deque(maxlen=20000)
        self.stats = {"spawned": 0, "completed": 0, "failed": 0,
                      "cancelled": 0, "resource_blocked": 0}
        self._next_id = 0
        self._lock = threading.RLock()

    def spawn(self, fn, cap: Capability, lane=Lane.SCALAR, units=1,
              priority=0, name=None) -> Task:
        if not isinstance(cap, Capability) or not cap.valid():
            raise PermissionError("valid compute capability required")
        if not isinstance(lane, Lane) or type(units) is not int or units < 1:
            raise ValueError("invalid lane or units")
        if type(priority) is not int or not -100 <= priority <= 100:
            raise ValueError("priority must be between -100 and 100")
        if not callable(fn):
            raise TypeError("task entrypoint must be callable")
        with self._lock:
            self._next_id += 1
            tid = self._next_id
            task_name = name or f"task-{tid}"
            if not cap.allows(R_COMPUTE, task_name):
                raise PermissionError("compute capability scope does not authorize task")
            if any(t.name == task_name for t in self.tasks.values()):
                raise ValueError("task name must be unique while active")
            task = Task(tid, task_name, None, cap, lane, units, priority)
            gen = fn(task)
            if not hasattr(gen, "__next__"):
                raise TypeError("task entrypoint must return a generator")
            task.gen = gen
            self.tasks[tid] = task
            heapq.heappush(self.ready, (-priority, tid))
            self.stats["spawned"] += 1
            self.trace.append((self.clock.now(), "spawn", task_name))
            return task

    def emit(self, event: str, payload=None):
        if not isinstance(event, str) or not event:
            raise ValueError("event name required")
        with self._lock:
            for task in self.waiters.pop(event, []):
                if task.id in self.tasks and task.state == "awaiting":
                    task.state = "ready"
                    heapq.heappush(self.ready, (-task.priority, task.id))
            self.trace.append((self.clock.now(), "event", event, payload))

    def step(self, max_tasks: int = 1):
        if type(max_tasks) is not int or not 1 <= max_tasks <= 10000:
            raise ValueError("max_tasks must be from 1 to 10000")
        ran = 0
        with self._lock:
            for task in self.tasks.values():
                if task.state == "sleeping" and task.wake_at <= self.clock.now():
                    task.state = "ready"
                    heapq.heappush(self.ready, (-task.priority, task.id))
            while self.ready and ran < max_tasks:
                _, tid = heapq.heappop(self.ready)
                task = self.tasks.get(tid)
                if task is None or task.state != "ready":
                    continue
                if task.lease is None:
                    try:
                        task.lease = self.mesh.allocate(task.lane, task.units, task.name)
                    except ResourceError:
                        task.state = "resource_blocked"
                        self.stats["resource_blocked"] += 1
                        continue
                try:
                    signal = next(task.gen)
                except StopIteration as stop:
                    self._finish(task, stop.value)
                except Exception as error:
                    self._fail(task, error)
                else:
                    self._handle(task, signal)
                ran += 1
        return ran

    def _handle(self, task, signal):
        if isinstance(signal, Yield) or signal is None:
            task.state = "ready"
            heapq.heappush(self.ready, (-task.priority, task.id))
        elif isinstance(signal, Sleep):
            if isinstance(signal.duration, bool) or not isinstance(signal.duration, (int, float)) or signal.duration < 0:
                self._fail(task, ValueError("sleep duration must be non-negative"))
                return
            task.state, task.wake_at = "sleeping", self.clock.now() + float(signal.duration)
        elif isinstance(signal, Await):
            if not isinstance(signal.event, str) or not signal.event:
                self._fail(task, ValueError("await event must be named"))
                return
            task.state = "awaiting"
            self.waiters[signal.event].append(task)
        elif isinstance(signal, SpawnReq):
            try:
                self.spawn(signal.fn, signal.cap, signal.lane, signal.units,
                           signal.priority, signal.name)
            except Exception as error:
                self._fail(task, error)
                return
            task.state = "ready"
            heapq.heappush(self.ready, (-task.priority, task.id))
        elif isinstance(signal, Done):
            self._finish(task, signal.value)
        else:
            self._fail(task, TypeError("unsupported scheduler signal"))

    def _release(self, task):
        if task.lease is not None:
            self.mesh.release(task.lease)
            task.lease = None
        for blocked in self.tasks.values():
            if blocked.state == "resource_blocked":
                blocked.state = "ready"
                heapq.heappush(self.ready, (-blocked.priority, blocked.id))

    def _finish(self, task, value):
        task.state, task.result = "done", value
        self._release(task)
        self.tasks.pop(task.id, None)
        self.stats["completed"] += 1
        self.trace.append((self.clock.now(), "finish", task.name))

    def _fail(self, task, error):
        task.state, task.error = "failed", type(error).__name__
        self._release(task)
        self.tasks.pop(task.id, None)
        self.stats["failed"] += 1
        self.trace.append((self.clock.now(), "fail", task.name, task.error))

    def cancel(self, task_id: int) -> bool:
        with self._lock:
            task = self.tasks.pop(task_id, None)
            if task is None:
                return False
            task.state = "cancelled"
            try:
                task.gen.close()
            finally:
                self._release(task)
                self.stats["cancelled"] += 1
            return True

    def snapshot(self):
        with self._lock:
            return {"clock": round(self.clock.now(), 6),
                    "tasks": {t.name: {"state": t.state, "lane": t.lane.value,
                                       "units": t.units, "priority": t.priority}
                              for t in self.tasks.values()},
                    "stats": dict(self.stats), "mesh": self.mesh.telemetry(),
                    "utilization": round(self.mesh.utilization(), 6)}
