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
    if not token:
        raise RuntimeError("NATS_TOKEN is required for every agent connection")
    return {"token": token}


def host_status(_args):
    return {
        "architecture": platform.machine(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "kvm_visible": Path("/dev/kvm").exists(),
    }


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


TOOLS = {"host_status": host_status, "memory_snapshot": memory_snapshot, "sha256_text": sha256_text}


def dispatch(task, policy):
    if not isinstance(task, dict):
        return {"ok": False, "error": "task must be an object"}
    task_id = str(task.get("id", ""))[:128]
    tool = task.get("tool")
    args = task.get("args", {})
    if not task_id or not isinstance(args, dict):
        return {"ok": False, "error": "task id and object args are required"}
    if tool in policy.get("privileged_tools", []):
        return {
            "ok": False,
            "status": "awaiting_human_approval",
            "task_id": task_id,
            "tool": tool,
            "approval_required": True,
            "execution": "not_executed",
        }
    if tool not in policy.get("allowed_tools", []) or tool not in TOOLS:
        return {"ok": False, "status": "denied", "task_id": task_id, "error": "tool is not allowlisted"}
    try:
        return {"ok": True, "status": "completed", "task_id": task_id, "tool": tool, "result": TOOLS[tool](args)}
    except (ValueError, TypeError) as error:
        return {"ok": False, "status": "invalid", "task_id": task_id, "error": str(error)}


def handle_agent_task(task, policy):
    """Validate and dispatch one bounded task; denied/invalid tasks enter the DLQ."""
    try:
        encoded = json.dumps(task, separators=(",", ":"), sort_keys=True).encode()
    except (TypeError, ValueError) as error:
        raise ValueError("agent task must be JSON serializable") from error
    if len(encoded) > MAX_MESSAGE:
        raise ValueError("agent task exceeds 16 KiB")
    result = dispatch(task, policy)
    if not result.get("ok", False) and result.get("status") != "awaiting_human_approval":
        raise ValueError(result.get("error", "agent task rejected"))
    return result


async def run():
    import sys

    try:
        from jetstream_runtime import durable_pull_subscribe, ensure_stream, process_message
    except ModuleNotFoundError:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workers"))
        from jetstream_runtime import durable_pull_subscribe, ensure_stream, process_message

    from nats.aio.client import Client as NATS

    policy = json.loads(Path(os.getenv("AETHER_AGENT_POLICY", "/app/policy.json")).read_text())
    nc = NATS()
    ca_file = os.getenv("NATS_CA_FILE")
    tls = ssl.create_default_context(cafile=ca_file) if ca_file else None
    await nc.connect(os.getenv("NATS_URL", "nats://nats:4222"), tls=tls, **nats_auth_options())
    js = nc.jetstream()
    await ensure_stream(
        js,
        "AETHER_AGENT",
        ["aether.agent.tasks", "aether.agent.results", "aether.agent.approvals"],
    )
    await ensure_stream(
        js,
        "AETHER_AGENT_DLQ",
        ["aether.agent.dead"],
        max_msgs=10000,
        max_bytes=64 * 1024 * 1024,
    )
    sub = await durable_pull_subscribe(js, "aether.agent.tasks", "aether-agent-v1")
    print("AETHER agent orchestrator ready; read-only tools and approval-only privileged requests", flush=True)
    try:
        while True:
            try:
                messages = await sub.fetch(1, timeout=5)
            except Exception:
                continue
            for msg in messages:
                await process_message(
                    msg,
                    js,
                    lambda task: handle_agent_task(task, policy),
                    "agent",
                    "aether.agent.results",
                    "aether.agent.dead",
                    approval_subject="aether.agent.approvals",
                )
    finally:
        await nc.drain()


if __name__ == "__main__":
    asyncio.run(run())
