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


def _max_deliveries():
    try:
        value = int(os.getenv("AETHER_MAX_DELIVERIES", "5"))
    except (TypeError, ValueError):
        value = 5
    return max(1, min(value, 10))


MAX_DELIVERIES = _max_deliveries()


def retry_delay(delivery_count):
    """Exponential retry delay, capped at one minute."""
    return min(2 ** max(0, int(delivery_count) - 1), 60)


def is_permanent_error(error):
    return isinstance(error, (ValueError, TypeError, UnicodeDecodeError, FileNotFoundError))


async def run():
    from nats.aio.client import Client as NATS
    from nats.js.api import AckPolicy, ConsumerConfig

    nc = NATS()
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"))
    js = nc.jetstream()
    try:
        await js.stream_info("AETHER_CPU")
    except Exception:
        await js.add_stream(name="AETHER_CPU", subjects=["aether.cpu.tasks", "aether.cpu.results"])
    try:
        await js.stream_info("AETHER_CPU_DLQ")
    except Exception:
        await js.add_stream(name="AETHER_CPU_DLQ", subjects=["aether.cpu.deadletter"])

    # A versioned durable ensures existing v1 consumers with implicit ack
    # settings cannot silently bypass bounded delivery/retry policy.
    consumer = ConsumerConfig(
        durable_name="aether-cpu-v2",
        ack_policy=AckPolicy.EXPLICIT,
        ack_wait=300,
        max_deliver=MAX_DELIVERIES,
        max_ack_pending=1,
    )
    sub = await js.pull_subscribe("aether.cpu.tasks", durable="aether-cpu-v2", config=consumer)
    print("AETHER CPU worker ready", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                payload = None
                try:
                    if len(msg.data) > 131072:
                        raise ValueError("message too large")
                    payload = json.loads(msg.data)
                    result = handle(payload)
                except Exception as error:
                    task_id = str(payload.get("id", ""))[:128] if isinstance(payload, dict) else ""
                    failure = {"id": task_id, "status": "failed", "error": str(error)[:256]}
                    if is_permanent_error(error):
                        await js.publish("aether.cpu.results", json.dumps(failure, sort_keys=True).encode())
                        await msg.ack()
                        continue
                    try:
                        deliveries = int(msg.metadata.num_delivered)
                    except Exception:
                        deliveries = 1
                    if deliveries < MAX_DELIVERIES:
                        await msg.nak(delay=retry_delay(deliveries))
                        continue
                    dead_letter = {
                        "id": task_id,
                        "status": "dead_lettered",
                        "delivery_count": deliveries,
                        "error": str(error)[:256],
                        "payload": payload if isinstance(payload, dict) else None,
                    }
                    await js.publish("aether.cpu.deadletter", json.dumps(dead_letter, sort_keys=True).encode())
                    await js.publish("aether.cpu.results", json.dumps(failure, sort_keys=True).encode())
                    await msg.ack()
                    continue
                await js.publish("aether.cpu.results", json.dumps(result, sort_keys=True).encode())
                await msg.ack()
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
