"""End-to-end JetStream publisher -> CPU worker -> result and DLQ acceptance."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from aether.nats_bus import BusError, JetStreamBus


def nats_auth_options():
    token = os.environ.get("NATS_TOKEN")
    return {"token": token} if token else {}


@pytest.mark.skipif(not os.environ.get("AETHER_NATS_URL"), reason="requires the NATS integration service")
def test_cpu_worker_round_trip_and_dead_letter_through_jetstream():
    root = Path(__file__).resolve().parents[1]
    nats_url = os.environ["AETHER_NATS_URL"]
    worker_path = str(root / "workers")
    inherited_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = worker_path if not inherited_pythonpath else worker_path + os.pathsep + inherited_pythonpath
    env = dict(os.environ, NATS_URL=nats_url, PYTHONPATH=pythonpath)
    worker = subprocess.Popen(
        [sys.executable, str(root / "workers/cpu/worker.py")],
        cwd=str(root),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    bus = JetStreamBus(nats_url)
    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            try:
                if bus.status()["available"]:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            pytest.fail("NATS JetStream did not become available")

        text = "AETHER JetStream integration proof"
        published = bus.publish_cpu("sha256", {"text": text})
        completed = False
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            for item in bus.results(50)["results"]:
                data = item.get("data", {})
                if data.get("id") == published["task_id"]:
                    assert data["status"] == "completed"
                    assert data["result"]["sha256"] == hashlib.sha256(text.encode()).hexdigest()
                    completed = True
                    break
            if completed:
                break
            time.sleep(0.25)
        assert completed, "CPU worker did not publish the matching JetStream result"

        async def publish_invalid_task():
            from nats.aio.client import Client as NATS

            nc = NATS()
            await nc.connect(servers=[nats_url], **nats_auth_options())
            try:
                await nc.jetstream().publish(
                    "aether.cpu.tasks",
                    json.dumps({"id": "invalid-task", "kind": "not-allowlisted"}).encode(),
                )
            finally:
                await nc.drain()

        asyncio.run(publish_invalid_task())
        dead_lettered = False
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            for item in bus.results(50)["results"]:
                data = item.get("data", {})
                if item.get("kind") == "cpu-dead" and data.get("status") == "dead_lettered":
                    assert data["worker"] == "cpu"
                    assert "unsupported CPU task" in data["error"]
                    dead_lettered = True
                    break
            if dead_lettered:
                break
            time.sleep(0.25)
        assert dead_lettered, "invalid CPU task was not persisted to the JetStream dead-letter stream"
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=5)


@pytest.mark.skipif(not os.environ.get("AETHER_NATS_URL"), reason="requires the NATS integration service")
def test_agent_worker_preserves_approval_and_dead_letters_denied_tools():
    root = Path(__file__).resolve().parents[1]
    nats_url = os.environ["AETHER_NATS_URL"]
    worker_path = str(root / "workers")
    inherited_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = worker_path if not inherited_pythonpath else worker_path + os.pathsep + inherited_pythonpath
    env = dict(
        os.environ,
        NATS_URL=nats_url,
        AETHER_AGENT_POLICY=str(root / "agents" / "policy.json"),
        PYTHONPATH=pythonpath,
    )
    worker = subprocess.Popen(
        [sys.executable, str(root / "agents" / "orchestrator.py")],
        cwd=str(root),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    bus = JetStreamBus(nats_url)

    async def publish_task(task):
        from nats.aio.client import Client as NATS

        nc = NATS()
        await nc.connect(servers=[nats_url], **nats_auth_options())
        try:
            await nc.jetstream().publish("aether.agent.tasks", json.dumps(task).encode())
        finally:
            await nc.drain()

    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            try:
                streams = bus.status().get("streams", {})
                if streams.get("agent", {}).get("exists") and streams.get("agent-dead", {}).get("exists"):
                    break
            except Exception:
                pass
            time.sleep(0.25)
        else:
            pytest.fail("agent JetStream streams did not become ready")

        approval_task = {"id": "approval-proof", "tool": "host_tune", "args": {}}
        asyncio.run(publish_task(approval_task))
        approved_event = False
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            for item in bus.results(50)["results"]:
                data = item.get("data", {})
                if item.get("kind") == "agent" and data.get("task_id") == "approval-proof":
                    assert data["status"] == "awaiting_human_approval"
                    assert data["approval_required"] is True
                    assert data["execution"] == "not_executed"
                    approved_event = True
            if approved_event:
                break
            time.sleep(0.25)
        assert approved_event, "privileged agent task did not emit an approval-only result"

        await_denied = {"id": "denied-proof", "tool": "shell", "args": {"cmd": "id"}}
        asyncio.run(publish_task(await_denied))
        dead_lettered = False
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            for item in bus.results(50)["results"]:
                data = item.get("data", {})
                if item.get("kind") == "agent-dead" and data.get("status") == "dead_lettered":
                    assert data["worker"] == "agent"
                    assert "not allowlisted" in data["error"]
                    dead_lettered = True
            if dead_lettered:
                break
            time.sleep(0.25)
        assert dead_lettered, "denied agent tool was not persisted to the dead-letter stream"
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=5)


def test_remote_nats_requires_authentication(monkeypatch):
    monkeypatch.delenv("AETHER_NATS_TOKEN", raising=False)
    bus = JetStreamBus("nats://nats:4222")
    with pytest.raises(BusError, match="required for all NATS connections"):
        bus._auth_options()


@pytest.mark.parametrize(
    "url",
    [
        "nats://127.0.0.1:4222",
        "nats://localhost:4222",
        "nats://[::1]:4222",
    ],
)
def test_loopback_nats_also_requires_explicit_token(monkeypatch, url):
    monkeypatch.delenv("AETHER_NATS_TOKEN", raising=False)
    with pytest.raises(BusError, match="AETHER_NATS_TOKEN is required for all NATS connections"):
        JetStreamBus(url)._auth_options()
    monkeypatch.setenv("AETHER_NATS_TOKEN", "test-loopback-token")
    assert JetStreamBus(url)._auth_options() == {"token": "test-loopback-token"}


def test_remote_nats_uses_configured_token(monkeypatch):
    monkeypatch.setenv("AETHER_NATS_TOKEN", "test-only-token")
    assert JetStreamBus("nats://nats:4222")._auth_options() == {"token": "test-only-token"}


def test_nats_url_without_hostname_is_rejected():
    with pytest.raises(BusError, match="must contain a hostname"):
        JetStreamBus("nats:///4222")._auth_options()


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:4222",
        "nats://localhost:not-a-port",
        "nats://[invalid-ipv6]:4222",
    ],
)
def test_malformed_nats_endpoint_is_rejected(monkeypatch, url):
    monkeypatch.delenv("AETHER_NATS_TOKEN", raising=False)
    with pytest.raises(BusError, match=r"valid hostname and port|scheme must be nats or tls"):
        JetStreamBus(url)._auth_options()


@pytest.mark.parametrize(
    "url",
    [
        "nats://localhost:0",
        "nats://localhost:65536",
    ],
)
def test_nats_endpoint_rejects_out_of_range_port(url):
    with pytest.raises(BusError, match=r"valid hostname and port|port must be between"):
        JetStreamBus(url)._auth_options()


@pytest.mark.skipif(not os.environ.get("AETHER_NATS_URL"), reason="requires the authenticated NATS integration service")
def test_nats_server_rejects_missing_and_invalid_tokens():
    """The live JetStream server must enforce the configured token, not merely client-side policy."""
    from nats.aio.client import Client as NATS

    parsed = urlsplit(os.environ["AETHER_NATS_URL"])
    bare_url = f"{parsed.scheme}://{parsed.hostname}:{parsed.port or 4222}"

    async def expect_rejection(token=None):
        client = NATS()
        options = {
            "servers": [bare_url],
            "connect_timeout": 2,
            "max_reconnect_attempts": 0,
            "allow_reconnect": False,
        }
        if token is not None:
            options["token"] = token
        try:
            with pytest.raises(Exception):  # noqa: B017 - nats-py raises differing types per server version
                await client.connect(**options)
        finally:
            if client.is_connected:
                await client.close()

    assert JetStreamBus(os.environ["AETHER_NATS_URL"]).status()["available"]
    awaitable = expect_rejection()
    asyncio.run(awaitable)
    asyncio.run(expect_rejection("definitely-not-the-configured-token"))
