import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.jobs import JobStore
from aether.workers import JobRunner


TOKEN = "test-operator-secret"


def run_server(tmp_path):
    Handler.store = JobStore(tmp_path / "jobs.sqlite3")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def post_action(server, action, token=TOKEN, origin=None):
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if origin:
        headers["Origin"] = origin
    request = Request(
        f"http://127.0.0.1:{server.server_port}/api/actions",
        data=json.dumps({"action": action}).encode(),
        headers=headers,
        method="POST",
    )
    return urlopen(request)


def post_kubevirt(server, action, token=TOKEN):
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    request = Request(
        f"http://127.0.0.1:{server.server_port}/api/kubevirt/{action}",
        data=b"{}",
        headers=headers,
        method="POST",
    )
    return urlopen(request)


def stop_server(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def test_resources_endpoint_and_authenticated_preflight_action(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    server, thread = run_server(tmp_path)
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/resources") as response:
            payload = json.loads(response.read())
            assert payload["enforcement"] == "not_configured_read_only"
        with post_action(server, "vm_preflight") as response:
            queued = json.loads(response.read())
            assert response.status == 202
            assert queued["execution"] == "read-only-worker"
        assert JobRunner(Handler.store).run_once() is True
        result = next(x for x in Handler.store.list() if x["id"] == queued["id"])
        assert result["status"] == "completed"
        assert result["result"]["execution"] == "preflight_only_no_vm_started"
        assert any(event["event"] == "action_requested" for event in Handler.store.list_audit())
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/audit") as response:
            audit = json.loads(response.read())
            assert any(event["event"] == "action_requested" for event in audit["events"])
    finally:
        stop_server(server, thread)


def test_os_build_action_is_operator_gated(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    server, thread = run_server(tmp_path)
    try:
        with post_action(server, "os_build") as response:
            queued = json.loads(response.read())
            assert queued["status"] == "awaiting_operator"
            assert queued["execution"] == "awaiting-explicit-host-operator"
        assert JobRunner(Handler.store).run_once() is False
    finally:
        stop_server(server, thread)


def test_rejects_untrusted_host_and_cross_origin_posts(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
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
        try:
            post_action(server, "vm_preflight", origin="https://attacker.example")
            assert False, "cross-origin POST must be rejected"
        except Exception as error:
            assert getattr(error, "code", None) == 403
    finally:
        stop_server(server, thread)


def test_actions_fail_closed_without_operator_token(tmp_path, monkeypatch):
    monkeypatch.delenv("AETHER_OPERATOR_TOKEN", raising=False)
    server, thread = run_server(tmp_path)
    try:
        try:
            post_action(server, "vm_preflight", token=None)
            assert False, "actions must be disabled without an operator token"
        except Exception as error:
            assert getattr(error, "code", None) == 503
        assert any(event["event"] == "operator_actions_disabled" for event in Handler.store.list_audit())
    finally:
        stop_server(server, thread)




def test_remote_api_reads_fail_closed_without_operator_token(tmp_path, monkeypatch):
    import aether.api as api_module

    monkeypatch.setattr(api_module, "API_HOST", "0.0.0.0")
    monkeypatch.delenv("AETHER_OPERATOR_TOKEN", raising=False)
    server, thread = run_server(tmp_path)
    try:
        request = Request(f"http://127.0.0.1:{server.server_port}/api/health")
        try:
            urlopen(request)
            assert False, "remote API reads must fail closed without operator token"
        except Exception as error:
            assert getattr(error, "code", None) == 503
    finally:
        stop_server(server, thread)

def test_actions_reject_invalid_operator_token(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", "expected-secret")
    server, thread = run_server(tmp_path)
    try:
        try:
            post_action(server, "vm_preflight", token="wrong-secret")
            assert False, "invalid operator token must be rejected"
        except Exception as error:
            assert getattr(error, "code", None) == 401
        assert any(event["event"] == "operator_auth_failed" for event in Handler.store.list_audit())
    finally:
        stop_server(server, thread)

def test_kubevirt_dashboard_status_and_start_stop_are_authenticated(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)

    class FakeKubeVirt:
        def status(self):
            return {"configured": True, "available": True, "vm_phase": "Running", "ready": True}

        def start(self):
            return {"accepted": True, "operation": "start"}

        def stop(self):
            return {"accepted": True, "operation": "stop"}

        def migrate(self):
            return {"accepted": True, "operation": "migrate"}

    Handler.kubevirt = FakeKubeVirt()
    server, thread = run_server(tmp_path)
    try:
        status_request = Request(
            f"http://127.0.0.1:{server.server_port}/api/kubevirt",
            headers={"Authorization": "Bearer " + TOKEN},
        )
        with urlopen(status_request) as response:
            status = json.loads(response.read())
            assert status["vm_phase"] == "Running"
            assert status["ready"] is True
        for action in ("start", "stop", "migrate"):
            with post_kubevirt(server, action) as response:
                result = json.loads(response.read())
                assert response.status == 202
                assert result["accepted"] is True
                assert result["action"] == action
        assert sum(event["event"] == "kubevirt_action" for event in Handler.store.list_audit()) == 3
        try:
            post_kubevirt(server, "start", token="wrong-secret")
            assert False, "KubeVirt lifecycle must reject invalid operator tokens"
        except Exception as error:
            assert getattr(error, "code", None) == 401
    finally:
        stop_server(server, thread)
