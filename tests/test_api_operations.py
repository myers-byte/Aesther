import json
import threading
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

from aether.api import Handler
from aether.diagnostics import diagnostic_snapshot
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


def stop_server(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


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
            raise AssertionError("untrusted Host must be rejected")
        except Exception as error:
            assert getattr(error, "code", None) == 400
        try:
            post_action(server, "vm_preflight", origin="https://attacker.example")
            raise AssertionError("cross-origin POST must be rejected")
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
            raise AssertionError("actions must be disabled without an operator token")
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
        request = Request(f"http://127.0.0.1:{server.server_port}/api/host")
        try:
            urlopen(request)
            raise AssertionError("non-loopback API reads must reject an empty operator token")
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
            raise AssertionError("invalid operator token must be rejected")
        except Exception as error:
            assert getattr(error, "code", None) == 401
        assert any(event["event"] == "operator_auth_failed" for event in Handler.store.list_audit())
    finally:
        stop_server(server, thread)


def test_health_probe_anonymous_access_is_loopback_only():
    from aether.api import is_loopback_client

    assert is_loopback_client(("127.0.0.1", 41000)) is True
    assert is_loopback_client(("::1", 41000, 0, 0)) is True
    assert is_loopback_client(("172.18.0.1", 41000)) is False
    assert is_loopback_client(("not-an-ip", 41000)) is False


def test_health_endpoint_requires_database_runtime_and_workers(tmp_path, monkeypatch):
    import time

    import aether.api as api

    monkeypatch.setattr(api, "API_HOST", "0.0.0.0")
    monkeypatch.delenv("AETHER_OPERATOR_TOKEN", raising=False)
    from urllib.error import HTTPError

    from aether.stochastica_runtime import StochasticaRuntime

    previous = (Handler.store, Handler.runtime, Handler.runner)
    server, thread = run_server(tmp_path)
    runtime = StochasticaRuntime(period_s=0.02)
    runner = JobRunner(Handler.store)
    Handler.runtime = runtime
    Handler.runner = runner
    runtime.start()
    runner.start()
    try:
        deadline = time.monotonic() + 2.0
        while runtime.status()["ticks"] == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/health", timeout=3) as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert payload["ok"] is True
            assert all(payload["checks"].values())

        # A dead worker pool must make readiness fail instead of reporting
        # a misleading healthy state to the container/system supervisor.
        runner.stop()
        try:
            urlopen(f"http://127.0.0.1:{server.server_port}/api/health", timeout=3)
            raise AssertionError("health must fail when the worker pool is stopped")
        except HTTPError as error:
            assert error.code == 503
    finally:
        stop_server(server, thread)
        runner.stop()
        runtime.stop()
        Handler.store, Handler.runtime, Handler.runner = previous


def test_systemd_notify_supports_abstract_socket_addresses(tmp_path, monkeypatch):
    import socket
    import time

    from aether.supervision import systemd_notify

    address = "\0aether-notify-{}-{}".format(__import__("os").getpid(), time.monotonic_ns())
    receiver = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    receiver.settimeout(2)
    receiver.bind(address)
    monkeypatch.setenv("NOTIFY_SOCKET", "@" + address[1:])
    try:
        assert systemd_notify("READY=1\nSTATUS=healthy")
        assert receiver.recv(256) == b"READY=1\nSTATUS=healthy"
    finally:
        receiver.close()


def test_container_watchdog_exits_after_sustained_critical_failure(tmp_path, monkeypatch):
    import threading

    import aether.supervision as supervision

    store = JobStore(tmp_path / "watchdog.sqlite3")
    exits = []
    finished = threading.Event()
    monkeypatch.setenv("AETHER_WATCHDOG_EXIT_ON_FAILURE", "1")
    monkeypatch.setenv("AETHER_WATCHDOG_INTERVAL_S", "0.1")
    monkeypatch.setenv("AETHER_WATCHDOG_FAILURE_LIMIT", "1")
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    monkeypatch.setenv("WATCHDOG_USEC", "0")

    def fake_exit(code):
        exits.append(code)
        finished.set()

    monkeypatch.setattr(supervision.os, "_exit", fake_exit)
    stop_event, watchdog = supervision.start_keepalive_watchdog(store, None, None)
    try:
        assert finished.wait(2)
        watchdog.join(timeout=1)
        assert exits == [1]
    finally:
        stop_event.set()
        watchdog.join(timeout=1)


def test_worker_runner_reconciles_dead_threads_without_duplicates(tmp_path):
    store = JobStore(tmp_path / "workers.sqlite3")
    runner = JobRunner(store, workers=2, poll_seconds=0.01)
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join(timeout=1)
    assert not dead.is_alive()
    runner.threads = [dead]
    first = runner.reconcile()
    assert first["ok"] is True
    assert first["restarted"] == 2
    assert len([thread for thread in runner.threads if thread.is_alive()]) == 2
    second = runner.reconcile()
    assert second["ok"] is True
    assert second["restarted"] == 0
    assert len([thread for thread in runner.threads if thread.is_alive()]) == 2
    runner.stop()


def test_diagnostic_endpoint_and_worker_repair_are_authenticated_and_audited(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    server, thread = run_server(tmp_path)
    runner = JobRunner(Handler.store, workers=2, poll_seconds=0.01)
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join(timeout=1)
    runner.threads = [dead]
    Handler.runner = runner
    Handler.runtime = type(
        "Runtime", (), {"period_s": 0.1, "status": lambda self: {"state": "LIVE", "ticks": 1, "last_tick_age_s": 0.01}}
    )()
    Handler.vm = type(
        "VM",
        (),
        {
            "status": lambda self: {"status": "stopped"},
            "preflight": lambda self: {"qemu": "/usr/bin/qemu-system-x86_64", "qemu_img": None, "kvm_device": False},
            "list_snapshots": lambda self: {"snapshots": []},
        },
    )()
    Handler.kubevirt = type("KubeVirt", (), {"status": lambda self: {"configured": False, "available": False}})()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/diagnostics") as response:
            diagnostic = json.loads(response.read())
            assert diagnostic["schema"] == "aether.system-diagnostics.v1"
            assert diagnostic["summary"]["domains"] == 17
            names = {item["name"] for item in diagnostic["checks"]}
            assert {
                "database",
                "job_workers",
                "stochastica_runtime",
                "entropy_security_invariant",
                "thermal_telemetry",
                "physical_harvester",
                "host_telemetry",
                "cgroup_resources",
                "storage_capacity",
                "qemu_runtime",
                "kvm_acceleration",
                "vm_lifecycle",
                "vm_disk_integrity",
                "vm_snapshot_integrity",
                "kubevirt_guest_plane",
                "jetstream_bus",
                "local_ai_runtime",
            } <= names
            assert any(
                item["name"] == "job_workers" and item["repair"] == "restart_missing_job_workers"
                for item in diagnostic["checks"]
            )
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/diagnostics/repair",
            data=json.dumps({"target": "job_workers"}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN},
            method="POST",
        )
        with urlopen(request) as response:
            result = json.loads(response.read())
            assert response.status == 200
            assert result["accepted"] is True
            assert result["repair"]["restarted"] == 2
            assert result["repair"]["alive"] == 2
        assert sum(event["event"] == "diagnostic_repair" for event in Handler.store.list_audit()) == 1
        bad_request = Request(
            f"http://127.0.0.1:{server.server_port}/api/diagnostics/repair",
            data=json.dumps({"target": "kernel"}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN},
            method="POST",
        )
        try:
            urlopen(bad_request)
            raise AssertionError("unapproved diagnostic repair targets must be rejected")
        except Exception as error:
            assert getattr(error, "code", None) == 400
    finally:
        runner.stop()
        stop_server(server, thread)


def test_kubevirt_dashboard_status_and_lifecycle_are_authenticated(tmp_path, monkeypatch):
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
        for action_name in ("start", "stop", "migrate"):
            with post_kubevirt(server, action_name) as response:
                result = json.loads(response.read())
                assert response.status == 202
                assert result["accepted"] is True
                assert result["action"] == action_name
        assert sum(event["event"] == "kubevirt_action" for event in Handler.store.list_audit()) == 3
        try:
            post_kubevirt(server, "start", token="wrong-secret")
            raise AssertionError("KubeVirt lifecycle must reject invalid operator tokens")
        except Exception as error:
            assert getattr(error, "code", None) == 401
    finally:
        stop_server(server, thread)


def test_diagnostic_runtime_repair_restarts_only_a_stopped_supervisor(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    server, thread = run_server(tmp_path)
    previous = Handler.runtime

    class FakeRuntime:
        period_s = 0.1

        def __init__(self):
            self.state = "STOPPED"
            self.ticks = 0

        def status(self):
            return {"state": self.state, "ticks": self.ticks, "last_tick_age_s": 0.0}

        def start(self):
            self.state = "LIVE"
            self.ticks = 1

    runtime = FakeRuntime()
    Handler.runtime = runtime
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/diagnostics/repair",
            data=json.dumps({"target": "stochastica_runtime"}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN},
            method="POST",
        )
        with urlopen(request) as response:
            result = json.loads(response.read())
            assert response.status == 200
            assert result["accepted"] is True
            assert result["repair"]["restarted"] is True
            assert result["repair"]["state"] == "LIVE"
        assert sum(event["event"] == "diagnostic_repair" for event in Handler.store.list_audit()) == 1
    finally:
        Handler.runtime = previous
        stop_server(server, thread)


def test_vm_disk_diagnostic_never_checks_an_active_guest_disk(tmp_path, monkeypatch):
    disk = tmp_path / "active.qcow2"
    disk.write_bytes(b"guest-disk")
    store = JobStore(tmp_path / "diag.sqlite3")

    class Runtime:
        period_s = 0.1

        def status(self):
            return {
                "state": "LIVE",
                "ticks": 2,
                "last_tick_age_s": 0.01,
                "reservoir": {"entropy_credit_bits": 0},
                "security": {"sensor_entropy_credit_bits": 0},
            }

    class VM:
        def status(self):
            return {"status": "running", "pid": 1234, "disk": str(disk)}

        def preflight(self):
            return {"qemu": "/usr/bin/qemu-system-x86_64", "qemu_img": "/usr/bin/qemu-img", "kvm_device": False}

        def list_snapshots(self):
            return {"snapshots": []}

    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("active guest disk must never be checked")),
    )
    diagnostic = diagnostic_snapshot(store, Runtime(), None, VM(), None)
    disk_check = next(item for item in diagnostic["checks"] if item["name"] == "vm_disk_integrity")
    assert disk_check["status"] == "not_observed"
    assert "active guest disk" in disk_check["detail"]


def test_unified_hypervisor_inventory_endpoint_is_read_only_and_versioned(tmp_path, monkeypatch):
    from aether.hypervisors import CONTRACT_VERSION

    previous = getattr(Handler, "hypervisors", None)
    Handler.hypervisors = type(
        "Inventory",
        (),
        {
            "snapshot": lambda self: {
                "schema": CONTRACT_VERSION,
                "observation_only": True,
                "backends": [{"id": "qemu-vmfleet", "lifecycle_authority": "aether_vmfleet"}],
            }
        },
    )()
    server, thread = run_server(tmp_path)
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/api/hypervisors") as response:
            payload = json.loads(response.read())
            assert response.status == 200
            assert payload["schema"] == CONTRACT_VERSION
            assert payload["observation_only"] is True
            assert payload["backends"][0]["id"] == "qemu-vmfleet"
    finally:
        stop_server(server, thread)
        if previous is None:
            delattr(Handler, "hypervisors")
        else:
            Handler.hypervisors = previous
