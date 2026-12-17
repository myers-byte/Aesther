"""Bounded CPU task worker for NATS JetStream; no shell execution."""
import asyncio
import hashlib
import json
import os
import ssl


def nats_auth_options():
    token = os.getenv("NATS_TOKEN")
    return {"token": token} if token else {}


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
    nc = NATS()
    ca_file = os.getenv("NATS_CA_FILE")
    tls = ssl.create_default_context(cafile=ca_file) if ca_file else None
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"), tls=tls, **nats_auth_options())
    js = nc.jetstream()
    try:
        await js.stream_info("AETHER_CPU")
    except Exception:
        await js.add_stream(name="AETHER_CPU",
                            subjects=["aether.cpu.tasks", "aether.cpu.results"])
    sub = await js.pull_subscribe("aether.cpu.tasks", durable="aether-cpu-v1")
    print("AETHER CPU worker ready", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                try:
                    if len(msg.data) > 131072:
                        raise ValueError("message too large")
                    result = handle(json.loads(msg.data))
                except Exception as error:
                    result = {"status": "failed", "error": str(error)[:256]}
                await js.publish("aether.cpu.results",
                                 json.dumps(result, sort_keys=True).encode())
                await msg.ack()
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
