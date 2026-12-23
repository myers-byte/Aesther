import json
import subprocess
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.jobs import JobStore
from aether.supervision import reconcile_vms_at_startup
from aether.vm import VMManager
from aether.vmfleet import VMFleet

TOKEN = "fleet-test-token"


def test_authenticated_vm_fleet_api_provisions_and_lists_instances(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    monkeypatch.setattr("aether.vm.shutil.which", lambda name: "/usr/bin/qemu-img" if name == "qemu-img" else None)

    real_run = subprocess.run

    def fake_run(command, **kwargs):
        if "qemu-img" not in command[0]:  # Python itself may run uname
            return real_run(command, **kwargs)
        with open(command[-2], "wb") as stream:
            stream.write(b"qcow2-fixture")
        return type("Completed", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr("aether.vm.subprocess.run", fake_run)
    previous = (Handler.store, Handler.vm, Handler.vmfleet)
    Handler.store = JobStore(tmp_path / "api.sqlite3")
    Handler.vm = VMManager(tmp_path / "vms", tmp_path / "default.qcow2")
    Handler.vmfleet = VMFleet(Handler.vm, max_instances=3)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN}
        request = Request(
            base + "/api/vms/create",
            data=json.dumps({"id": "ci-runner", "size_gib": 8}).encode(),
            headers=headers,
            method="POST",
        )
        with urlopen(request) as response:
            created = json.loads(response.read())
            assert response.status == 201
            assert created["id"] == "ci-runner"

        with urlopen(Request(base + "/api/vms", headers={"Authorization": "Bearer " + TOKEN})) as response:
            inventory = json.loads(response.read())
            assert inventory["count"] == 2
            assert {item["id"] for item in inventory["instances"]} == {"default", "ci-runner"}

        with urlopen(Request(base + "/api/vms/ci-runner", headers={"Authorization": "Bearer " + TOKEN})) as response:
            state = json.loads(response.read())
            assert state["status"] == "stopped"

        with urlopen(
            Request(base + "/api/vms/ci-runner/inspect", headers={"Authorization": "Bearer " + TOKEN})
        ) as response:
            inspection = json.loads(response.read())
            assert inspection["qmp"]["available"] is False
            assert inspection["network"]["mode"] == "user-nat"

        with urlopen(
            Request(base + "/api/vms/ci-runner/agent", headers={"Authorization": "Bearer " + TOKEN})
        ) as response:
            agent = json.loads(response.read())
            assert agent["available"] is False
            assert agent["reason"] == "VM is not running"

        denied_agent = Request(base + "/api/vms/ci-runner/agent", headers={"Authorization": "Bearer invalid"})
        try:
            urlopen(denied_agent)
            raise AssertionError("guest-agent inspection must require operator authentication")
        except Exception as error:
            assert getattr(error, "code", None) == 401

        denied = Request(
            base + "/api/vms/create",
            data=b'{"id":"denied","size_gib":8}',
            headers={"Content-Type": "application/json", "Authorization": "Bearer invalid"},
            method="POST",
        )
        try:
            urlopen(denied)
            raise AssertionError("invalid operator token must not provision a VM")
        except Exception as error:
            assert getattr(error, "code", None) == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        Handler.store, Handler.vm, Handler.vmfleet = previous


def test_vm_fleet_reconcile_requires_operator_auth_and_returns_safe_report(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    previous = (Handler.store, Handler.vm, Handler.vmfleet)
    Handler.store = JobStore(tmp_path / "reconcile.sqlite3")
    Handler.vm = VMManager(tmp_path / "vms", tmp_path / "default.qcow2")
    Handler.vmfleet = VMFleet(Handler.vm, max_instances=2)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        denied = Request(
            base + "/api/vms/reconcile",
            data=b"{}",
            headers={"Content-Type": "application/json", "Authorization": "Bearer invalid"},
            method="POST",
        )
        try:
            urlopen(denied)
            raise AssertionError("reconciliation must require operator authentication")
        except Exception as error:
            assert getattr(error, "code", None) == 401

        request = Request(
            base + "/api/vms/reconcile",
            data=b"{}",
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN},
            method="POST",
        )
        with urlopen(request) as response:
            report = json.loads(response.read())
            assert response.status == 200
            assert report["autostart"] is False
            assert report["signals_sent"] is False
            assert report["summary"]["verified"] == 1
            assert report["instances"][0]["id"] == "default"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        Handler.store, Handler.vm, Handler.vmfleet = previous


def test_api_startup_runs_fail_closed_vm_reconciliation(capsys):
    class FakeFleet:
        called = False

        def reconcile(self):
            self.called = True
            return {
                "summary": {"verified": 2, "fail_closed": 1, "unavailable": 0},
                "autostart": False,
                "signals_sent": False,
            }

    fleet = FakeFleet()
    report = reconcile_vms_at_startup(fleet)
    assert fleet.called is True
    assert report["autostart"] is False
    assert report["signals_sent"] is False
    assert "verified=2 fail_closed=1" in capsys.readouterr().out


def test_api_startup_reconcile_failure_does_not_hide_control_plane(capsys):
    class BrokenFleet:
        def reconcile(self):
            raise OSError("state directory unavailable")

    report = reconcile_vms_at_startup(BrokenFleet())
    assert "error" in report
    assert report["autostart"] is False
    assert report["signals_sent"] is False
    assert "WARNING" in capsys.readouterr().out
