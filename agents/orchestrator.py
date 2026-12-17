"""NATS JetStream agent orchestrator with a strict read-only tool policy."""
import asyncio
import hashlib
import json
import os
import platform
import ssl
from pathlib import Path

MAX_MESSAGE = 16 * 1024


def nats_auth_options():
    token = os.getenv("NATS_TOKEN")
    return {"token": token} if token else {}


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


async def run():
    from nats.aio.client import Client as NATS
    policy = json.loads(Path(os.getenv("AETHER_AGENT_POLICY", "/app/policy.json")).read_text())
    nc = NATS()
    ca_file = os.getenv("NATS_CA_FILE")
    tls = ssl.create_default_context(cafile=ca_file) if ca_file else None
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"), tls=tls, **nats_auth_options())
    js = nc.jetstream()
    try:
        await js.stream_info("AETHER_AGENT")
    except Exception:
        await js.add_stream(name="AETHER_AGENT",
                            subjects=["aether.agent.tasks", "aether.agent.results",
                                      "aether.agent.approvals"])
    sub = await js.pull_subscribe("aether.agent.tasks", durable="aether-agent-v1")
    print("AETHER agent orchestrator ready; read-only tools only", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                if len(msg.data) > MAX_MESSAGE:
                    result = {"ok": False, "error": "message exceeds size limit"}
                else:
                    try:
                        result = dispatch(json.loads(msg.data), policy)
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        result = {"ok": False, "error": "invalid JSON task"}
                await js.publish("aether.agent.results",
                                 json.dumps(result, sort_keys=True).encode())
                if result.get("status") == "awaiting_human_approval":
                    await js.publish("aether.agent.approvals",
                                     json.dumps(result, sort_keys=True).encode())
                await msg.ack()
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
