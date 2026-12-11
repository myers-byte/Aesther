"""NATS JetStream agent orchestrator with a strict read-only tool policy."""
import asyncio
import hashlib
import json
import os
import platform
from pathlib import Path

MAX_MESSAGE = 16 * 1024


def host_status(_args):
    return {"architecture": platform.machine(), "platform": platform.platform(),
            "cpu_count": os.cpu_count(), "kvm_visible": Path("/dev/kvm").exists()}


def memory_snapshot(_args):
    values = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            if key in {"MemTotal", "MemAvailable"}:
                values[key] = int(value.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    return values


def sha256_text(args):
    value = args.get("text", "")
    if not isinstance(value, str) or len(value) > 8192:
        raise ValueError("text must be a string of at most 8192 characters")
    return {"sha256": hashlib.sha256(value.encode()).hexdigest()}


TOOLS = {"host_status": host_status, "memory_snapshot": memory_snapshot,
         "sha256_text": sha256_text}


def dispatch(task, policy):
    if not isinstance(task, dict):
        return {"ok": False, "error": "task must be an object"}
    task_id = str(task.get("id", ""))[:128]
    tool = task.get("tool")
    args = task.get("args", {})
    if not task_id or not isinstance(args, dict):
        return {"ok": False, "error": "task id and object args are required"}
    if tool in policy.get("privileged_tools", []):
        return {"ok": False, "status": "awaiting_human_approval",
                "task_id": task_id, "tool": tool,
                "approval_required": True, "execution": "not_executed"}
    if tool not in policy.get("allowed_tools", []) or tool not in TOOLS:
        return {"ok": False, "status": "denied", "task_id": task_id,
                "error": "tool is not allowlisted"}
    try:
        return {"ok": True, "status": "completed", "task_id": task_id,
                "tool": tool, "result": TOOLS[tool](args)}
    except (ValueError, TypeError) as error:
        return {"ok": False, "status": "invalid", "task_id": task_id,
                "error": str(error)}


def _max_deliveries():
    try:
        value = int(os.getenv("AETHER_MAX_DELIVERIES", "5"))
    except (TypeError, ValueError):
        value = 5
    return max(1, min(value, 10))


MAX_DELIVERIES = _max_deliveries()


def retry_delay(delivery_count):
    return min(2 ** max(0, int(delivery_count) - 1), 60)


async def process_message(js, msg, policy):
    payload = None
    try:
        if len(msg.data) > MAX_MESSAGE:
            raise ValueError("message exceeds size limit")
        payload = json.loads(msg.data)
        result = dispatch(payload, policy)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError, TypeError) as error:
        result = {"ok": False, "status": "invalid", "error": str(error)[:256]}
        await js.publish("aether.agent.results", json.dumps(result, sort_keys=True).encode())
        await msg.ack()
        return "invalid"
    except Exception as error:
        try:
            deliveries = int(msg.metadata.num_delivered)
        except Exception:
            deliveries = 1
        if deliveries < MAX_DELIVERIES:
            await msg.nak(delay=retry_delay(deliveries))
            return "retry"
        dead_letter = {
            "status": "dead_lettered",
            "delivery_count": deliveries,
            "error": str(error)[:256],
            "payload": payload if isinstance(payload, dict) else None,
        }
        await js.publish("aether.agent.deadletter", json.dumps(dead_letter, sort_keys=True).encode())
        failure = {"ok": False, "status": "failed", "error": str(error)[:256]}
        await js.publish("aether.agent.results", json.dumps(failure, sort_keys=True).encode())
        await msg.ack()
        return "dead_lettered"

    await js.publish("aether.agent.results", json.dumps(result, sort_keys=True).encode())
    if result.get("status") == "awaiting_human_approval":
        await js.publish("aether.agent.approvals", json.dumps(result, sort_keys=True).encode())
    await msg.ack()
    return result.get("status", "completed")


async def run():
    from nats.aio.client import Client as NATS
    from nats.js.api import AckPolicy, ConsumerConfig

    policy = json.loads(Path(os.getenv("AETHER_AGENT_POLICY", "/app/policy.json")).read_text())
    nc = NATS()
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"))
    js = nc.jetstream()
    try:
        await js.stream_info("AETHER_AGENT")
    except Exception:
        await js.add_stream(name="AETHER_AGENT",
                            subjects=["aether.agent.tasks", "aether.agent.results",
                                      "aether.agent.approvals"])
    try:
        await js.stream_info("AETHER_AGENT_DLQ")
    except Exception:
        await js.add_stream(name="AETHER_AGENT_DLQ", subjects=["aether.agent.deadletter"])

    consumer = ConsumerConfig(
        durable_name="aether-agent-v2",
        ack_policy=AckPolicy.EXPLICIT,
        ack_wait=300,
        max_deliver=MAX_DELIVERIES,
        max_ack_pending=1,
    )
    sub = await js.pull_subscribe("aether.agent.tasks", durable="aether-agent-v2", config=consumer)
    print("AETHER agent orchestrator ready; read-only tools only", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                await process_message(js, msg, policy)
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
