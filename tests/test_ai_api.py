import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.jobs import JobStore


class FakeAI:
    def status(self):
        return {"available": True, "model_configured": True, "model_available": True, "configured_model": "test-model"}

    def generate(self, prompt):
        return {"model": "test-model", "response": "answer:" + prompt, "done": True}


def test_ai_status_and_authenticated_generation(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", "test-token")
    Handler.store = JobStore(tmp_path / "jobs.sqlite3")
    Handler.ai = FakeAI()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/ai/status", timeout=3) as response:
            assert json.loads(response.read())["model_available"] is True
        request = Request(
            base + "/api/ai/generate",
            data=json.dumps({"prompt": "hello"}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer test-token"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            assert json.loads(response.read())["response"] == "answer:hello"
        assert any(event["event"] == "ai_generate" for event in Handler.store.list_audit())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
