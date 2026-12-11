"""Bounded CPU task worker for NATS JetStream; no shell execution."""
import asyncio
import hashlib
import json
import os


def handle(task):
    if not isinstance(task, dict):
        raise ValueError("task must be an object")
    task_id = str(task.get("id", ""))[:128]
    kind = task.get("kind")
    if not task_id:
        raise ValueError("task id is required")
    if kind == "sha256":
        value = task.get("text", "")
        if not isinstance(value, str) or len(value) > 65536:
            raise ValueError("text must be at most 65536 characters")
        result = {"sha256": hashlib.sha256(value.encode()).hexdigest()}
    elif kind == "sum_ints":
        values = task.get("values")
        if not isinstance(values, list) or len(values) > 100000:
            raise ValueError("values must be a list of at most 100000 integers")
        if any(type(v) is not int for v in values):
            raise ValueError("all values must be integers")
        result = {"sum": sum(values)}
    else:
        raise ValueError("unsupported CPU task")
    return {"id": task_id, "status": "completed", "result": result}


async def run():
    from nats.aio.client import Client as NATS
    from jetstream_runtime import ensure_stream, durable_pull_subscribe, process_message

    nc = NATS()
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"))
    js = nc.jetstream()
    await ensure_stream(js, "AETHER_CPU", ["aether.cpu.tasks", "aether.cpu.results"])
    await ensure_stream(js, "AETHER_CPU_DLQ", ["aether.cpu.dead"])
    sub = await durable_pull_subscribe(js, "aether.cpu.tasks", "aether-cpu-v1")
    print("AETHER CPU worker ready", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                await process_message(
                    msg, js, handle, "cpu",
                    "aether.cpu.results",
                    "aether.cpu.dead",
                )
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
