"""COGNITION, LatentBus, Studio, Enclave and data-only SELF protocol."""

from __future__ import annotations

import hashlib
import hmac
import itertools
import json
import math
import random
import secrets
import threading
from collections import defaultdict, deque

from .aether_core import (
    R_ENCLAVE,
    R_MODEL_LOAD,
    R_MODEL_TRAIN,
    R_SELF_FORK,
    R_SELF_MERGE,
    Capability,
    sleep,
)


class TinyMLP:
    """Small deterministic MLP; inputs/targets are validated and bounded."""

    def __init__(self, sizes, seed=0):
        if not isinstance(sizes, (list, tuple)) or not 2 <= len(sizes) <= 8:
            raise ValueError("network must have 2..8 layers")
        if not all(type(n) is int and 1 <= n <= 4096 for n in sizes):
            raise ValueError("layer widths must be integers from 1..4096")
        if sum(sizes) > 8192 or math.prod(sizes) > 1_000_000:
            raise ValueError("network exceeds configured model size")
        self.sizes = list(sizes)
        rng = random.Random(seed)
        self.W, self.b = [], []
        for fan_in, fan_out in itertools.pairwise(sizes):
            scale = math.sqrt(2.0 / fan_in)
            self.W.append([[rng.gauss(0, scale) for _ in range(fan_in)] for _ in range(fan_out)])
            self.b.append([0.0] * fan_out)

    @staticmethod
    def _vector(values, length, label):
        if not isinstance(values, (list, tuple)) or len(values) != length:
            raise ValueError(f"{label} must contain exactly {length} values")
        if not all(
            isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and abs(x) <= 1e6
            for x in values
        ):
            raise ValueError(f"{label} contains a non-finite or out-of-range value")
        return [float(x) for x in values]

    def forward(self, x):
        a = self._vector(x, self.sizes[0], "input")
        for idx, (weights, bias) in enumerate(zip(self.W, self.b, strict=True)):
            z = [sum(w * v for w, v in zip(row, a, strict=True)) + bias[j] for j, row in enumerate(weights)]
            a = z if idx == len(self.W) - 1 else [max(0.0, v) for v in z]
        return a

    def train(self, x, y, lr=0.05):
        a0 = self._vector(x, self.sizes[0], "input")
        target = self._vector(y, self.sizes[-1], "target")
        if isinstance(lr, bool) or not isinstance(lr, (int, float)) or not 0 < lr <= 1:
            raise ValueError("learning rate must be in (0, 1]")
        acts, zs = [a0], []
        a = a0
        for idx, (weights, bias) in enumerate(zip(self.W, self.b, strict=True)):
            z = [sum(w * v for w, v in zip(row, a, strict=True)) + bias[j] for j, row in enumerate(weights)]
            zs.append(z)
            a = z[:] if idx == len(self.W) - 1 else [max(0.0, v) for v in z]
            acts.append(a[:])
        loss = sum((a[j] - target[j]) ** 2 for j in range(len(a))) / len(a)
        grad = [2 * (a[j] - target[j]) / len(a) for j in range(len(a))]
        for layer in reversed(range(len(self.W))):
            gz = (
                grad[:]
                if layer == len(self.W) - 1
                else [grad[j] if zs[layer][j] > 0 else 0.0 for j in range(len(grad))]
            )
            old_weights = [row[:] for row in self.W[layer]]
            prev_grad = [sum(old_weights[j][i] * gz[j] for j in range(len(gz))) for i in range(len(acts[layer]))]
            for j, row in enumerate(self.W[layer]):
                for i in range(len(row)):
                    row[i] -= float(lr) * gz[j] * acts[layer][i]
                self.b[layer][j] -= float(lr) * gz[j]
            grad = prev_grad
        return loss


class Model:
    def __init__(self, name, network: TinyMLP, capability: Capability):
        self.name, self.network, self.capability = name, network, capability
        self.version, self.calls = 1, 0
        self.losses = deque(maxlen=200)

    def infer(self, values, scope=None):
        if not self.capability.allows(R_MODEL_LOAD, self.name):
            raise PermissionError("model.load capability required")
        self.calls += 1
        return self.network.forward(values)

    def train_step(self, x, y, lr=0.05, scope=None):
        if not self.capability.allows(R_MODEL_TRAIN, self.name):
            raise PermissionError("model.train capability required")
        loss = self.network.train(x, y, lr)
        self.losses.append(loss)
        return loss

    def stats(self):
        return {
            "name": self.name,
            "version": self.version,
            "calls": self.calls,
            "loss": self.losses[-1] if self.losses else None,
            "average_loss": sum(self.losses) / len(self.losses) if self.losses else None,
        }


class LatentBus:
    """Bounded, process-local pub/sub. No network bridge is implicit."""

    def __init__(self, clock, max_topics=256, max_subscribers=1024, queue_size=256, history_size=5000):
        self.clock = clock
        self.max_topics, self.max_subscribers = max_topics, max_subscribers
        self.queue_size = queue_size
        self.subs, self.queues = defaultdict(list), defaultdict(deque)
        self.history = deque(maxlen=history_size)
        self._sid = 0
        self._lock = threading.RLock()

    def subscribe(self, topic):
        if not isinstance(topic, str) or not topic or len(topic) > 128:
            raise ValueError("invalid topic")
        with self._lock:
            if topic not in self.subs and len(self.subs) >= self.max_topics:
                raise RuntimeError("topic limit reached")
            if self._sid >= self.max_subscribers:
                raise RuntimeError("subscriber limit reached")
            self._sid += 1
            self.subs[topic].append(self._sid)
            self.queues[self._sid] = deque(maxlen=self.queue_size)
            return self._sid

    def publish(self, topic, message):
        if not isinstance(topic, str) or len(topic) > 128:
            raise ValueError("invalid topic")
        if len(json.dumps(message, default=str)) > 16384:
            raise ValueError("message exceeds 16 KiB")
        with self._lock:
            self.history.append((self.clock.now(), topic, message))
            for sid in self.subs.get(topic, ()):
                self.queues[sid].append(message)

    def poll(self, sid):
        with self._lock:
            queue = self.queues.get(sid)
            return queue.popleft() if queue else None

    def peek(self, sid):
        with self._lock:
            queue = self.queues.get(sid)
            return queue[0] if queue else None


class Agent:
    def __init__(self, name, goal, model, bus, capability, kernel):
        self.name, self.goal, self.model = name, goal, model
        self.bus, self.capability, self.kernel = bus, capability, kernel
        self.sid = bus.subscribe("agent." + name)
        self.memory = deque(maxlen=64)
        self.steps, self.actions = 0, deque(maxlen=100)

    @staticmethod
    def _encode(message):
        digest = hashlib.sha256(repr(message).encode("utf-8")).digest()
        return [byte / 255.0 for byte in digest[:8]]

    def loop(self, ctx):
        while self.steps < 500:
            message = self.bus.poll(self.sid)
            if message is None:
                message = {"observation": self.steps, "virtual_time": ctx.now()}
            self.memory.append(message)
            output = self.model.infer(self._encode(message), self.name)
            action = "scan" if output[0] > 0 else "wait"
            self.actions.append(action)
            self.bus.publish("world", {"agent": self.name, "action": action, "virtual_time": ctx.now()})
            self.steps += 1
            yield sleep(0.5)
        return {"agent": self.name, "steps": self.steps}


class Studio:
    """Fixed-timestep deterministic scene loop; bounded catch-up prevents spirals."""

    def __init__(self, hz=60, max_catchup_steps=5):
        if isinstance(hz, bool) or not isinstance(hz, (int, float)) or not 1 <= hz <= 1000:
            raise ValueError("studio hz must be from 1 to 1000")
        if type(max_catchup_steps) is not int or not 1 <= max_catchup_steps <= 32:
            raise ValueError("invalid catch-up bound")
        self.dt = 1.0 / float(hz)
        self.max_catchup_steps = max_catchup_steps
        self.accumulator = 0.0
        self.tick = 0
        self.scenes = {}
        self._lock = threading.RLock()

    def register(self, name, update):
        if not isinstance(name, str) or not name or len(name) > 128 or not callable(update):
            raise ValueError("invalid scene")
        with self._lock:
            if name in self.scenes:
                raise ValueError("scene already registered")
            self.scenes[name] = update

    def advance(self, elapsed):
        if (
            isinstance(elapsed, bool)
            or not isinstance(elapsed, (int, float))
            or not math.isfinite(elapsed)
            or elapsed < 0
            or elapsed > 10
        ):
            raise ValueError("elapsed time must be finite and in [0, 10]")
        with self._lock:
            self.accumulator = min(self.accumulator + float(elapsed), self.dt * self.max_catchup_steps)
            steps = 0
            while self.accumulator + 1e-12 >= self.dt and steps < self.max_catchup_steps:
                for update in tuple(self.scenes.values()):
                    update(self.dt, self.tick)
                self.accumulator -= self.dt
                self.tick += 1
                steps += 1
            return {"steps": steps, "tick": self.tick, "interpolation": self.accumulator / self.dt}


class Enclave:
    """Sealed in-process context. This is NOT TEE or hardware attestation."""

    def __init__(self, audit, attestor=None):
        if not callable(audit):
            raise TypeError("audit callback required")
        self.audit, self.attestor = audit, attestor
        self._key = secrets.token_bytes(32)
        self._contexts = {}

    def seal(self, name, payload, capability: Capability):
        if not capability.allows(R_ENCLAVE, name):
            raise PermissionError("enclave capability required")
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        if len(raw) > 65536:
            raise ValueError("sealed context exceeds 64 KiB")
        nonce = secrets.token_bytes(16)
        tag = hmac.new(self._key, nonce + raw, hashlib.sha256).hexdigest()
        handle = secrets.token_hex(16)
        self._contexts[handle] = (nonce, raw, tag, name)
        self.audit("enclave.seal", {"name": name, "handle": handle})
        return handle

    def open(self, handle, capability: Capability):
        record = self._contexts.get(handle)
        if record is None:
            raise KeyError("unknown sealed context")
        nonce, raw, tag, name = record
        if not capability.allows(R_ENCLAVE, name):
            raise PermissionError("enclave capability required")
        expected = hmac.new(self._key, nonce + raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(tag, expected):
            raise ValueError("sealed context integrity failure")
        self.audit("enclave.open", {"name": name, "handle": handle})
        return json.loads(raw)

    def attest(self):
        if self.attestor is None:
            return {"available": False, "mode": "software_only", "reason": "no hardware-backed attestor configured"}
        result = self.attestor()
        if not isinstance(result, dict) or result.get("verified") is not True:
            raise RuntimeError("attestor did not provide verified evidence")
        return {"available": True, "mode": "external_attestor", "evidence": result}


class SelfProtocol:
    """Fork/merge data manifests only; never clones executable code or privileges."""

    def __init__(self, audit, signing_key=None):
        if not callable(audit):
            raise TypeError("audit callback required")
        self.audit = audit
        self.key = signing_key or secrets.token_bytes(32)

    def fork(self, manifest, capability: Capability, target):
        if not capability.allows(R_SELF_FORK, "self"):
            raise PermissionError("self.fork capability required")
        if not isinstance(manifest, dict) or len(json.dumps(manifest, default=str)) > 65536:
            raise ValueError("fork manifest must be a bounded JSON object")
        child = {
            "schema": "aether-fork/v1",
            "parent_digest": hashlib.sha256(json.dumps(manifest, sort_keys=True, default=str).encode()).hexdigest(),
            "target": str(target),
            "manifest": manifest,
        }
        raw = json.dumps(child, sort_keys=True, separators=(",", ":")).encode()
        child["signature"] = hmac.new(self.key, raw, hashlib.sha256).hexdigest()
        self.audit("self.fork", {"target": str(target), "digest": child["parent_digest"]})
        return child

    def merge(self, current, incoming, capability: Capability):
        if not capability.allows(R_SELF_MERGE, "self"):
            raise PermissionError("self.merge capability required")
        if not isinstance(incoming, dict) or incoming.get("schema") != "aether-fork/v1":
            raise ValueError("unsupported fork manifest")
        signature = incoming.get("signature")
        body = {k: v for k, v in incoming.items() if k != "signature"}
        raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        expected = hmac.new(self.key, raw, hashlib.sha256).hexdigest()
        if not isinstance(signature, str) or not hmac.compare_digest(signature, expected):
            raise PermissionError("fork manifest signature invalid")
        if not isinstance(current, dict) or not isinstance(body.get("manifest"), dict):
            raise ValueError("merge inputs must be objects")
        merged = dict(current)
        conflicts = []
        for key, value in body["manifest"].items():
            if key in merged and merged[key] != value:
                conflicts.append(key)
            else:
                merged[key] = value
        self.audit("self.merge", {"conflicts": sorted(conflicts)})
        return {"merged": merged, "conflicts": sorted(conflicts), "applied": not bool(conflicts)}
