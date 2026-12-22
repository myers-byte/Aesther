"""NATS JetStream task publisher and bounded result reader."""

import asyncio
import json
import math
import os
import ssl
import uuid
from urllib.parse import urlsplit

STREAMS = {
    "agent": ("AETHER_AGENT", ["aether.agent.tasks", "aether.agent.results", "aether.agent.approvals"]),
    "cpu": ("AETHER_CPU", ["aether.cpu.tasks", "aether.cpu.results"]),
}
MAX_MESSAGE = 16 * 1024

RESULT_SCAN_FACTOR = 4


def _decode_result(data):
    try:
        return json.loads(data)
    except (ValueError, TypeError):
        return {"error": "invalid result JSON"}


class BusError(RuntimeError):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


class JetStreamBus:
    def __init__(self, url=None):
        self.url = url or os.environ.get("AETHER_NATS_URL", "nats://127.0.0.1:4222")

    def _auth_options(self):
        try:
            parsed = urlsplit(self.url)
            hostname = parsed.hostname
            port = parsed.port
        except (TypeError, ValueError):
            raise BusError("NATS URL must contain a valid hostname and port", 400) from None
        if parsed.scheme not in {"nats", "tls"}:
            raise BusError("NATS URL scheme must be nats or tls", 400)
        if not hostname:
            raise BusError("NATS URL must contain a hostname", 400)
        if port is not None and not 1 <= port <= 65535:
            raise BusError("NATS URL port must be between 1 and 65535", 400)

        token = os.environ.get("AETHER_NATS_TOKEN")
        if not token:
            raise BusError("AETHER_NATS_TOKEN is required for all NATS connections", 503)
        return {"token": token}

    def _tls_options(self):
        ca_file = os.environ.get("AETHER_NATS_CA_FILE")
        return {"tls": ssl.create_default_context(cafile=ca_file)} if ca_file else {}

    def _run(self, coroutine):
        try:
            return asyncio.run(coroutine)
        except RuntimeError as error:
            coroutine.close()
            raise BusError("NATS operation cannot run inside an active event loop: " + str(error)) from error

    async def _connect(self):
        try:
            from nats.aio.client import Client as NATS
        except ImportError:
            raise BusError("nats-py is not installed in this runtime") from None
        nc = NATS()
        try:
            await nc.connect(
                servers=[self.url],
                connect_timeout=2,
                max_reconnect_attempts=0,
                allow_reconnect=False,
                **self._tls_options(),
                **self._auth_options(),
            )
        except Exception as error:
            raise BusError(f"NATS connection failed: {error}") from error
        return nc

    async def _ensure_stream(self, js, stream, subjects):
        try:
            await js.stream_info(stream)
            return
        except Exception:
            pass
        try:
            await js.add_stream(name=stream, subjects=subjects)
        except Exception:
            try:
                await js.stream_info(stream)
            except Exception as error:
                raise BusError(f"JetStream stream {stream} unavailable: {error}") from error

    async def _publish(self, kind, subject, message):
        stream, subjects = STREAMS[kind]
        payload = json.dumps(message, separators=(",", ":"), sort_keys=True).encode()
        if len(payload) > MAX_MESSAGE:
            raise BusError("Task payload exceeds 16 KiB", 413)
        nc = await self._connect()
        try:
            js = nc.jetstream()
            await self._ensure_stream(js, stream, subjects)
            ack = await js.publish(subject, payload, timeout=3)
            return {"status": "published", "task_id": message["id"], "stream": ack.stream, "sequence": ack.seq}
        except BusError:
            raise
        except Exception as error:
            raise BusError(f"JetStream publish failed: {error}") from error
        finally:
            try:
                await nc.drain()
            except Exception:
                pass

    def publish_agent(self, tool, args):
        allowed = {"host_status", "memory_snapshot", "sha256_text"}
        if tool not in allowed or not isinstance(args, dict):
            raise BusError("Agent tool is not in the read-only allowlist", 400)
        if tool == "sha256_text" and (not isinstance(args.get("text", ""), str) or len(args.get("text", "")) > 8192):
            raise BusError("sha256_text accepts at most 8192 characters", 400)
        task = {"id": uuid.uuid4().hex, "tool": tool, "args": args}
        return self._run(self._publish("agent", "aether.agent.tasks", task))

    def publish_cpu(self, kind, values):
        if not isinstance(values, dict):
            raise BusError("CPU task payload must be an object", 400)
        if kind == "sha256":
            value = values.get("text", "")
            if not isinstance(value, str) or len(value) > 65536:
                raise BusError("CPU SHA-256 text is too large", 400)
            payload = {"text": value}
        elif kind == "sum_ints":
            items = values.get("values")
            if not isinstance(items, list) or len(items) > 4000 or any(type(v) is not int for v in items):
                raise BusError("sum_ints requires at most 4000 integer values", 400)
            payload = {"values": items}
        elif kind == "capability_probe":
            payload = {}
        elif kind == "onnx_inference":
            model = values.get("model")
            tensor = values.get("input")
            shape = values.get("shape")
            if (
                not isinstance(model, str)
                or not model.endswith(".onnx")
                or model.startswith("/")
                or ".." in model.split("/")
            ):
                raise BusError("CPU model must be a relative .onnx path in the offline model cache", 400)
            if (
                not isinstance(tensor, list)
                or not 1 <= len(tensor) <= 4096
                or any(
                    type(v) not in (int, float)
                    or (isinstance(v, float) and not math.isfinite(v))
                    or abs(v) > 3.4028235e38
                    for v in tensor
                )
            ):
                raise BusError("CPU input must be a bounded numeric list (1..4096 values)", 400)
            if shape is not None and (
                not isinstance(shape, list)
                or not shape
                or any(type(dim) is not int or dim < 1 for dim in shape)
                or math.prod(shape) != len(tensor)
            ):
                raise BusError("CPU input shape must contain positive integers", 400)
            payload = {"model": model, "input": tensor}
            if shape is not None:
                payload["shape"] = shape
        else:
            raise BusError("CPU task kind is not allowlisted", 400)
        task = {"id": uuid.uuid4().hex, "kind": kind, **payload}
        return self._run(self._publish("cpu", "aether.cpu.tasks", task))

    def publish_gpu(self, kind, values):
        """Deprecated compatibility alias; all inference is dispatched to CPU."""
        result = self.publish_cpu(kind, values)
        result["execution_backend"] = "CPUExecutionProvider"
        result["deprecated_gpu_route"] = True
        return result

    async def _status(self):
        nc = await self._connect()
        try:
            js = nc.jetstream()
            result = {}
            for kind, (stream, _subjects) in STREAMS.items():
                try:
                    info = await js.stream_info(stream)
                    result[kind] = {
                        "exists": True,
                        "messages": info.state.messages,
                        "last_sequence": info.state.last_seq,
                    }
                except Exception:
                    result[kind] = {"exists": False, "messages": 0, "last_sequence": 0}
            for kind, stream in (("agent-dead", "AETHER_AGENT_DLQ"), ("cpu-dead", "AETHER_CPU_DLQ")):
                try:
                    info = await js.stream_info(stream)
                    result[kind] = {
                        "exists": True,
                        "messages": info.state.messages,
                        "last_sequence": info.state.last_seq,
                    }
                except Exception:
                    result[kind] = {"exists": False, "messages": 0, "last_sequence": 0}
            return {
                "available": True,
                "url": self.url,
                "streams": result,
                "execution_policy": "CPU-only; bounded retries and persisted dead letters",
            }
        finally:
            try:
                await nc.drain()
            except Exception:
                pass

    def status(self):
        return self._run(self._status())

    async def _recent_messages(self, js, stream, subject, limit):
        """Return up to ``limit`` newest messages for a subject, oldest first."""
        try:
            message = await js.get_last_msg(stream, subject)
        except Exception:
            return []  # the stream or subject has no messages yet
        found = [message]
        # Tasks and results share a stream, so scan a bounded window behind the newest result.
        oldest = max(0, message.seq - limit * RESULT_SCAN_FACTOR)
        for sequence in range(message.seq - 1, oldest, -1):
            if len(found) >= limit:
                break
            try:
                message = await js.get_msg(stream, sequence)
            except Exception:
                continue  # expired or acknowledged work-queue entry
            if message.subject == subject:
                found.append(message)
        return found[::-1]

    async def _results(self, limit):
        nc = await self._connect()
        try:
            js = nc.jetstream()
            results = []
            subjects = {
                "agent": ("AETHER_AGENT", ["aether.agent.results", "aether.agent.approvals"]),
                "cpu": ("AETHER_CPU", ["aether.cpu.results"]),
                "agent-dead": ("AETHER_AGENT_DLQ", ["aether.agent.dead"]),
                "cpu-dead": ("AETHER_CPU_DLQ", ["aether.cpu.dead"]),
            }
            for kind, (stream, filters) in subjects.items():
                for subject in filters:
                    results += [
                        {"kind": kind, "subject": msg.subject, "sequence": msg.seq, "data": _decode_result(msg.data)}
                        for msg in await self._recent_messages(js, stream, subject, limit)
                    ]
            # Sequences are per stream, so keep each stream's newest results together.
            return {"results": results}
        finally:
            try:
                await nc.drain()
            except Exception:
                pass

    def results(self, limit=20):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise BusError("Result limit must be 1..50", 400)
        return self._run(self._results(limit))
