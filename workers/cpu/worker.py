"""Bounded CPU task worker for NATS JetStream; no shell execution."""
import asyncio
import json
import os

from runtime import ensure_stream, handle_delivery
from nats.js.api import AckPolicy, ConsumerConfig


def handle(task):
    if not isinstance(task, dict):
        raise ValueError("task must be an object")
    task_id = str(task.get("id", ""))[:128]
    kind = task.get("kind")
    if not task_id:
        raise ValueError("task id is required")
    if kind == "sha256":
        import hashlib
        value = task.get("text", "")
        if not isinstance(value, str) or len(value) > 65536:
            raise ValueError("text must be at most 65536 characters")
        result = {"sha256": hashlib.sha256(value.encode()).hexdigest()}
    elif kind == "sum_ints":
        values = task.get("values")
        if not isinstance(values, list) or len(values) > 100000:
            raise ValueError("values must be a list of at most 100000 integers")
        if any(type(value) is not int for value in values):
            raise ValueError("all values must be integers")
        result = {"sum": sum(values)}
    else:
        raise ValueError("unsupported CPU task")
    return {"id": task_id, "status": "completed", "result": result}


async def run():
    from nats.aio.client import Client as NATS
    nc = NATS()
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"))
    js = nc.jetstream()
    try:
        await js.stream_info("AETHER_CPU")
    except Exception:
        await js.add_stream(name="AETHER_CPU",
                            subjects=["aether.cpu.tasks", "aether.cpu.results"])
    await ensure_stream(js, "AETHER_CPU_DLQ", "aether.cpu.dead")
    config = ConsumerConfig(
        durable_name="aether-cpu-v2",
        ack_policy=AckPolicy.EXPLICIT,
        ack_wait=120,
        max_ack_pending=8,
    )
    sub = await js.pull_subscribe("aether.cpu.tasks", durable="aether-cpu-v2", config=config)
    print("AETHER CPU worker ready (5-delivery retry budget, DLQ enabled)", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for message in messages:
                await handle_delivery(
                    js, message, handle, "aether.cpu.results", "aether.cpu.dead", "cpu"
                )
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
