import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.jobs import JobStore
from aether.ledger import Ledger
from aether.vm import VMManager
from aether.vmfleet import VMFleet
from aether.warden import Warden


def test_vm_read_status_and_operator_gated_stop(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", "test-token")
    Handler.store = JobStore(tmp_path / "jobs.sqlite3")
    Handler.vm = VMManager(tmp_path / "vms", tmp_path / "guest.qcow2")
    monkeypatch.setattr(
        Handler, "warden", Warden(VMFleet(Handler.vm), Ledger(tmp_path / "ledger.sqlite3")), raising=False
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/api/vm", timeout=3) as response:
            assert json.loads(response.read())["status"] == "stopped"
        with urlopen(base + "/api/preflight", timeout=3) as response:
            assert json.loads(response.read())["disk_exists"] is False
        with urlopen(base + "/api/vm/log", timeout=3) as response:
            assert "log" in json.loads(response.read())
        with urlopen(base + "/api/vm/snapshots", timeout=3) as response:
            assert json.loads(response.read())["snapshots"] == []
        request = Request(
            base + "/api/vm/stop",
            data=b"{}",
            headers={"Content-Type": "application/json", "Authorization": "Bearer test-token"},
            method="POST",
        )
        with urlopen(request, timeout=3) as response:
            assert json.loads(response.read())["status"] == "stopped"
        restore = Request(
            base + "/api/vm/restore",
            data=b'{"name":"checkpoint","confirmation":"wrong"}',
            headers={"Content-Type": "application/json", "Authorization": "Bearer test-token"},
            method="POST",
        )
        try:
            urlopen(restore, timeout=3)
            raise AssertionError("restore must require exact confirmation")
        except Exception as error:
            assert getattr(error, "code", None) == 400
        assert any(event["event"] == "vm_action" for event in Handler.store.list_audit())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
