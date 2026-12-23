import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.jobs import JobStore


class FakeBus:
    def status(self):
        return {"available": True, "streams": {"agent": {"exists": True}}}

    def results(self):
        return {"results": [{"kind": "cpu", "data": {"status": "completed"}}]}

    def publish_agent(self, tool, args):
        return {"status": "published", "task_id": "task-agent", "stream": "AETHER_AGENT", "sequence": 1}

    def publish_cpu(self, kind, data):
        return {"status": "published", "task_id": "task-cpu", "stream": "AETHER_CPU", "sequence": 2}

    def publish_gpu(self, kind, data):
        return {"status": "published", "task_id": "task-gpu", "stream": "AETHER_GPU", "sequence": 3}


def test_nats_bus_api_is_operator_gated(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", "test-token")
    Handler.store = JobStore(tmp_path / "jobs.sqlite3")
    Handler.bus = FakeBus()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/bus/status", timeout=3) as response:
            assert json.loads(response.read())["available"] is True
        request = Request(
            base + "/api/bus/agent",
            data=b'{"tool":"host_status","args":{}}',
            headers={"Content-Type": "application/json", "Authorization": "Bearer test-token"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            assert response.status == 202
            assert json.loads(response.read())["task_id"] == "task-agent"
        with urlopen(base + "/api/bus/results", timeout=3) as response:
            assert json.loads(response.read())["results"][0]["kind"] == "cpu"
        assert any(event["event"] == "bus_task_published" for event in Handler.store.list_audit())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
