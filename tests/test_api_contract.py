"""Run the real HTTP handler and check the contract end to end."""

import hashlib
import hmac
import json
import os
from pathlib import Path

import pytest
from support import TOKEN, LiveServer

import aether
from aether import api, routes, stochastica_routes
from aether.cloud_hypervisor import CloudHypervisorManager
from aether.federation import Federation
from aether.firecracker import FirecrackerManager
from aether.guardian import Guardian
from aether.hypervisors import HypervisorInventory
from aether.images import Images
from aether.inference import InferenceEngine
from aether.jobs import JobStore
from aether.kubevirt import KubeVirtClient
from aether.ledger import Ledger
from aether.libvirt_probe import LibvirtProbe
from aether.machine import Machines
from aether.stochastica_cognition import StochasticaCognition
from aether.stochastica_runtime import StochasticaRuntime
from aether.timelines import Timelines
from aether.vm import VMManager
from aether.vmfleet import VMFleet
from aether.warden import Warden
from aether.workers import JobRunner

ROOT = Path(__file__).resolve().parents[1]


class FakeModel:
    """Stand-in for Ollama that records prompts."""

    model = "fake"

    def __init__(self):
        self.prompts = []

    def status(self):
        return {"available": True, "model_available": True}

    def generate(self, prompt, options=None):
        self.prompts.append(prompt)
        return {"model": "fake", "response": f"answer {len(self.prompts)}", "eval_count": 3}


class FakeBus:
    def status(self):
        return {"available": True, "streams": {}}

    def results(self):
        return {"results": []}


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_OPERATOR_TOKEN", TOKEN)
    handler = type("IsolatedHandler", (api.Handler,), {"log_message": lambda *_: None})
    handler.store = JobStore(tmp_path / "jobs.sqlite3", ledger=Ledger(tmp_path / "ledger.sqlite3"))
    handler.vm = VMManager(tmp_path / "vms", tmp_path / "guest.qcow2")
    handler.vmfleet = VMFleet(handler.vm)
    handler.timelines = Timelines(handler.vmfleet)
    handler.warden = Warden(handler.vmfleet, handler.store.ledger, handler.timelines.source_of)
    handler.vmfleet.warden = handler.warden
    handler.machines = Machines(handler.vmfleet, Images(tmp_path / "images"), handler.warden, "x86_64")
    handler.ai = FakeModel()
    handler.bus = FakeBus()
    handler.engine = InferenceEngine(tmp_path / "ai", binary="")
    handler.guardian = Guardian(handler.timelines)
    handler.federation = Federation(tmp_path / "node", JobStore(tmp_path / "node.sqlite3"))
    handler.firecracker = FirecrackerManager(tmp_path / "fc")
    handler.kubevirt = KubeVirtClient()
    handler.libvirt = LibvirtProbe()
    handler.cloud_hypervisor = CloudHypervisorManager(tmp_path / "cloud-hypervisor")
    handler.hypervisors = HypervisorInventory(
        handler.vmfleet, handler.libvirt, handler.kubevirt, handler.cloud_hypervisor
    )
    handler.runtime = StochasticaRuntime(period_s=0.02)
    handler.cognition = StochasticaCognition(tmp_path / "cognition.json")
    handler.runner = JobRunner(handler.store)
    handler.runtime.start()
    handler.runner.start()
    server = LiveServer(handler)
    server.handler = handler
    yield server
    server.close()
    handler.runner.stop()
    handler.runtime.stop()


@pytest.mark.parametrize("path", sorted(routes.GET_ROUTES))
def test_every_read_route_answers_with_json(live, path):
    status, payload = live.json("GET", path)
    assert status in (200, 503), payload
    assert "internal error" not in str(payload.get("error", ""))


@pytest.mark.parametrize(
    "path", [*sorted(routes.POST_ROUTES), *(f"/api/vm/{action}" for action in routes.VM_ACTIONS), "/api/vms/lab/start"]
)
def test_every_operator_route_rejects_a_missing_or_wrong_token(live, path):
    assert live.json("POST", path)[0] == 401
    assert live.json("POST", path, token="wrong")[0] == 401


def test_non_ascii_token_is_rejected_cleanly(live):
    assert live.json("POST", "/api/jobs", token="caf\u00e9")[0] == 401


@pytest.mark.parametrize("path", ["", "/inspect", "/serial"])
def test_unknown_guest_read_is_a_404(live, path):
    status, payload = live.json("GET", f"/api/vms/missing{path}")
    assert status == 404
    assert "does not exist" in payload["error"]


def test_unknown_guest_action_is_a_404_and_audited(live):
    assert live.json("POST", "/api/vms/missing/stop", token=TOKEN)[0] == 404
    assert any(event["event"] == "request_rejected" for event in live.handler.store.list_audit())


def test_guest_agent_read_requires_the_operator_token(live):
    assert live.json("GET", "/api/vms/default/agent")[0] == 401
    assert live.json("GET", "/api/vms/default/agent", token=TOKEN)[0] == 200


def test_fleet_actions_are_audited_as_vm_actions(live):
    status, _ = live.json("POST", "/api/vms/default/stop", token=TOKEN)
    assert status == 200
    event = live.handler.store.list_audit()[0]
    assert (event["event"], event["subject"]) == ("vm_action", "/api/vms/default/stop")


def test_unexpected_read_failure_returns_500_without_internals(live, monkeypatch, capsys):
    def explode(_handler):
        raise RuntimeError("secret internal path")

    monkeypatch.setitem(routes.GET_ROUTES, "/api/host", explode)
    status, payload = live.json("GET", "/api/host")
    assert status == 500
    assert "secret" not in json.dumps(payload)
    assert "secret internal path" in capsys.readouterr().err


@pytest.mark.parametrize("path", ["/nope", "/api/nope", "/api/vms/BAD!", "/stochastica/../README.md"])
def test_unknown_and_escaping_paths_are_404(live, path):
    assert live.request("GET", path)[0] == 404


@pytest.mark.parametrize("path", ["/api/nope", "/api/vm/explode", "/api/vms/default/disk"])
def test_unknown_actions_are_404(live, path):
    assert live.json("POST", path, token=TOKEN)[0] == 404


def test_pages_are_served_with_security_headers(live):
    for path in ("/", "/stochastica/", "/stochastica/engineering.html", "/stochastica/harvester.html"):
        status, headers, body = live.request("GET", path)
        assert status == 200 and body
        assert headers["Content-Security-Policy"].startswith(("default-src 'none'", "default-src 'self'"))
        assert headers["X-Content-Type-Options"] == "nosniff"


def test_metrics_are_prometheus_text(live):
    status, headers, body = live.request("GET", "/metrics")
    assert status == 200 and headers["Content-Type"].startswith("text/plain")
    assert b"aether_cpu_threads" in body


def test_repeated_requests_do_not_accumulate_database_handles(live):
    def handles():
        found = 0
        for entry in Path("/proc/self/fd").iterdir():
            try:
                found += "jobs.sqlite3" in os.readlink(entry)
            except OSError:
                continue
        return found

    for _ in range(60):
        assert live.request("GET", "/api/jobs")[0] == 200
    # The worker thread may hold one connection (database plus WAL files) at the moment of sampling.
    assert handles() <= 6


def test_failed_transaction_rolls_back(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    with pytest.raises(RuntimeError), store.db() as connection:
        connection.execute("INSERT INTO jobs(id,kind,status,created) VALUES('x','host_snapshot','queued',1)")
        raise RuntimeError("abort")
    assert store.list() == []


def test_browser_features_require_an_origin(live):
    assert live.json("POST", "/stochastica/features")[0] == 403
    assert live.json("POST", "/stochastica/features", Origin="http://attacker.example")[0] == 403
    assert live.json("POST", "/stochastica/features", Origin=live.origin)[0] == 400  # accepted, then validated


def test_harvester_samples_need_a_valid_signature(live, monkeypatch):
    monkeypatch.delenv("AETHER_HARVESTER_HMAC_KEY", raising=False)
    assert live.json("POST", "/stochastica/energy-sample")[0] == 503
    key = "k" * 32
    monkeypatch.setenv("AETHER_HARVESTER_HMAC_KEY", key)
    headers = {"X-Harvester-Signature": hmac.new(key.encode(), b"other", hashlib.sha256).hexdigest()}
    assert live.json("POST", "/stochastica/energy-sample", **headers)[0] == 401


def test_chat_is_bounded_and_reflection_is_a_second_pass(live):
    path = "/stochastica/cognition/chat"
    status, payload = live.json("POST", path, {"message": "hello", "history": [{"role": "user", "content": "hi"}]})
    assert status == 200
    assert (payload["reflection_passes"], payload["response"], payload["eval_count"]) == (2, "answer 2", 6)
    assert payload["cognition"]["sensor_entropy_credit_bits"] == 0
    assert "USER: hi" in live.handler.ai.prompts[0] and "verification pass" in live.handler.ai.prompts[1]
    assert live.json("POST", path, {"message": "hello", "reflect": False})[1]["reflection_passes"] == 1

    limit = stochastica_routes.MAX_MESSAGE_CHARS
    status, payload = live.json("POST", path, {"message": "x" * (limit + 1)})
    assert status == 400 and str(limit) in payload["error"]
    for bad in ({"num_ctx": 1}, {"cpu_threads": True}, {"temperature": 9}, {"top_p": 0}, {"history": ["x"]}):
        assert live.json("POST", path, {"message": "hello", **bad})[0] == 400


def test_remote_bind_protects_reads_and_cognition(live, monkeypatch):
    monkeypatch.setattr(api, "API_HOST", "0.0.0.0")
    monkeypatch.delenv("AETHER_LOOPBACK_PUBLISHED_CONTAINER", raising=False)
    monkeypatch.delenv("AETHER_STOCHASTICA_STATUS_PUBLIC", raising=False)
    for path in ("/api/host", "/metrics", "/api/vms/default/serial"):
        assert live.request("GET", path)[0] == 401
        assert live.request("GET", path, token=TOKEN)[0] == 200
    assert live.request("GET", "/api/health")[0] in (200, 503)  # loopback container probe
    assert live.request("GET", "/stochastica/cognition/status")[0] == 403
    assert live.request("GET", "/stochastica/runtime-status")[0] == 403
    assert live.json("POST", "/stochastica/cognition/train")[0] == 403


def test_realm_fabric_is_observation_only(live):
    status, payload = live.json("GET", "/api/realm-fabric")
    assert status == 200
    assert set(payload["plans"]) == {"microvm", "container", "wasm", "capsule", "any"}


def test_health_reports_the_package_version(live):
    assert live.json("GET", "/api/health")[1]["version"] == aether.__version__


def test_client_disconnect_is_not_an_error():
    class Gone:
        def write(self, _data):
            raise BrokenPipeError

    handler = api.Handler.__new__(api.Handler)
    handler.wfile = Gone()
    handler.request_version = "HTTP/1.1"
    handler.requestline = "GET / HTTP/1.1"
    handler.client_address = ("127.0.0.1", 1)
    handler.close_connection = False
    handler.send_json(200, {})
    assert handler.close_connection is True
