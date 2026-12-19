import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.jobs import JobStore


TOKEN = "cloud-hypervisor-test-token"


class FakeCloudHypervisor:
    binary = "/usr/bin/cloud-hypervisor"

    def __init__(self):
        self.calls = []

    def status(self):
        return {"status": "stopped", "managed": True}

    def stop(self):
        self.calls.append("stop")
        return {"status": "stopped"}

    def reconcile(self):
        self.calls.append("reconcile")
        return {"status": "stopped", "action": "verified_stopped"}


class FakeFleet:
    def __init__(self):
        self.calls = []

    def start_external(self, backend_id, manager, memory_mib, cpus, allocations):
        self.calls.append((backend_id, memory_mib, cpus, allocations))
        return {"status": "running", "backend": backend_id}


def server_for(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    Handler.store = JobStore(tmp_path / "jobs.sqlite3")
    Handler.cloud_hypervisor = FakeCloudHypervisor()
    Handler.vmfleet = FakeFleet()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def post(server, action, token=TOKEN):
    request = Request(
        "http://127.0.0.1:{0}/api/cloud-hypervisor/{1}".format(server.server_port, action),
        data=json.dumps({"memory_mib": 1024, "cpus": 2}).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
        method="POST",
    )
    return urlopen(request)


def close(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def test_cloud_hypervisor_start_is_authenticated_and_uses_fleet_admission(tmp_path, monkeypatch):
    server, thread = server_for(tmp_path, monkeypatch)
    try:
        with post(server, "start") as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert payload["backend"] == "cloud-hypervisor"
        assert Handler.vmfleet.calls[0][0:3] == ("cloud-hypervisor", 1024, 2)
        assert Handler.vmfleet.calls[0][3][0]["id"] == "cloud-hypervisor"
    finally:
        close(server, thread)


def test_cloud_hypervisor_control_rejects_missing_operator_token(tmp_path, monkeypatch):
    server, thread = server_for(tmp_path, monkeypatch)
    try:
        try:
            post(server, "stop", token="wrong")
            assert False, "invalid operator token must be rejected"
        except Exception as error:
            assert getattr(error, "code", None) == 401
        assert Handler.cloud_hypervisor.calls == []
    finally:
        close(server, thread)


def test_cloud_hypervisor_stop_and_reconcile_are_audited(tmp_path, monkeypatch):
    server, thread = server_for(tmp_path, monkeypatch)
    try:
        with post(server, "stop") as response:
            assert json.loads(response.read())["status"] == "stopped"
        with post(server, "reconcile") as response:
            assert json.loads(response.read())["action"] == "verified_stopped"
        assert Handler.cloud_hypervisor.calls == ["stop", "reconcile"]
        events = Handler.store.list_audit()
        assert any(item["event"] == "cloud_hypervisor_stop" for item in events)
        assert any(item["event"] == "cloud_hypervisor_reconcile" for item in events)
    finally:
        close(server, thread)
