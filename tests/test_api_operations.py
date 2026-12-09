import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.jobs import JobStore
from aether.workers import JobRunner


def run_server(tmp_path):
    Handler.store = JobStore(tmp_path / "jobs.sqlite3")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_resources_endpoint_and_safe_preflight_action(tmp_path):
    server, thread = run_server(tmp_path)
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/resources") as response:
            payload = json.loads(response.read())
            assert payload["enforcement"] == "not_configured_read_only"

        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/actions",
            data=json.dumps({"action": "vm_preflight"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            queued = json.loads(response.read())
            assert response.status == 202
            assert queued["execution"] == "read-only-worker"

        assert JobRunner(Handler.store).run_once() is True
        result = next(x for x in Handler.store.list() if x["id"] == queued["id"])
        assert result["status"] == "completed"
        assert result["result"]["execution"] == "preflight_only_no_vm_started"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_os_build_action_is_operator_gated(tmp_path):
    server, thread = run_server(tmp_path)
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/actions",
            data=json.dumps({"action": "os_build"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            queued = json.loads(response.read())
            assert queued["status"] == "awaiting_operator"
            assert queued["execution"] == "awaiting-explicit-host-operator"
        assert JobRunner(Handler.store).run_once() is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)



def test_rejects_untrusted_host_and_cross_origin_posts(tmp_path):
    server, thread = run_server(tmp_path)
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/health",
            headers={"Host": "attacker.example"},
        )
        try:
            urlopen(request)
            assert False, "untrusted Host must be rejected"
        except Exception as error:
            assert getattr(error, "code", None) == 400

        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/actions",
            data=json.dumps({"action": "vm_preflight"}).encode(),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://attacker.example",
            },
            method="POST",
        )
        try:
            urlopen(request)
            assert False, "cross-origin POST must be rejected"
        except Exception as error:
            assert getattr(error, "code", None) == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
