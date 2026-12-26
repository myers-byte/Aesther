"""MVCF-X² isolated coordinator tests; no host mutation."""

import hashlib
import json
import shutil
import subprocess

import pytest

from mvcf_x2.service import AetherClient, Coordinator, MVCFError, Store, _validate_local_aether_url


class FakeAether:
    def __init__(self):
        self.calls = []
        self.job_status = "queued"
        self.host_machine = "aarch64"
        self.plan_blocked = []

    def request(self, path, body=None):
        self.calls.append((path, body))
        if path == "/api/vms":
            return {"count": 1, "instances": []}
        if path == "/api/host":
            return {"machine": self.host_machine}
        if path == "/api/machines/plan":
            return {"blocked": self.plan_blocked, "spec": body["machine"], "digest": "machine-digest"}
        if path == "/api/jobs":
            return {"id": "f" * 32, "status": "queued"}
        if path == "/api/jobs/" + "f" * 32:
            return {"status": self.job_status}

        if path.endswith("/start"):
            return {"status": "running"}
        if path.endswith("/stop"):
            return {"status": "stopped"}
        if path.endswith("/snapshot"):
            return {"name": "snap-1"}
        return {}


def test_store_separate_db_and_hmac_key(tmp_path):
    store = Store(tmp_path)
    payload = {"id": "workstation", "epoch": 1}
    assert store.sign(payload) == store.sign(payload)
    assert len(store.sign(payload)) == 64
    assert (tmp_path / "identity.key").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "mvcf.sqlite3").exists()


def test_create_vco_delegates_to_vm_fleet(tmp_path):
    aether = FakeAether()
    coordinator = Coordinator(Store(tmp_path), aether)
    result = coordinator.create_vco({"id": "desktop", "role": "desktop"})
    assert result["runtime"] == "provisioning"
    assert result["desktop"] is True
    assert result["provision_job_id"] == "f" * 32
    assert aether.calls[0] == ("/api/host", None)
    assert aether.calls[1][0] == "/api/machines/plan"
    assert aether.calls[1][1]["machine"]["os"] == "ubuntu-24"
    assert aether.calls[1][1]["machine"]["features"] == {"gpu": "virtio"}
    assert aether.calls[1][1]["machine"]["packages"] == ["ubuntu-desktop-minimal"]
    assert aether.calls[1][1]["machine"]["run"] == [
        "systemctl set-default graphical.target",
        "systemctl enable gdm3",
        "printf '%s\\n' '[daemon]' 'AutomaticLoginEnable=True' 'AutomaticLogin=ubuntu' > /etc/gdm3/custom.conf",
        "systemctl restart gdm3",
    ]
    assert aether.calls[2] == (
        "/api/jobs",
        {"kind": "machine_up", "payload": {"machine": aether.calls[1][1]["machine"]}},
    )
    assert coordinator.store.rows("vcos")[0]["id"] == "desktop"


@pytest.mark.parametrize(
    "payload",
    [
        {"id": "default"},
        {"id": "../escape"},
        {"id": "BadName"},
        {"id": "x", "role": "root"},
        {"id": "x", "cpus": True},
        {"id": "x", "memory_mib": 1},
        {"id": "x", "disk_gib": 1},
        {"id": "x", "role": "desktop", "memory_mib": 1024},
        {"id": "x", "role": "desktop", "disk_gib": 16},
    ],
)
def test_invalid_contract_rejected_without_backend_call(tmp_path, payload):
    aether = FakeAether()
    with pytest.raises(MVCFError):
        Coordinator(Store(tmp_path), aether).create_vco(payload)
    assert aether.calls == []


def test_lane_raw_token_returned_once_and_hash_stored(tmp_path):
    coordinator = Coordinator(Store(tmp_path), FakeAether())
    coordinator.create_vco({"id": "sandbox", "role": "sandbox"})
    lane = coordinator.create_lane({"vco_id": "sandbox"})
    stored = coordinator.store.rows("lanes")[0]
    assert stored["token_hash"] == hashlib.sha256(lane["token"].encode()).hexdigest()
    assert lane["token"] not in json.dumps(stored)
    assert coordinator.revoke_lane(lane["lane_id"])["revoked"] is True


def test_snapshot_record_is_backend_reference_not_full_pc_claim(tmp_path):
    aether = FakeAether()
    coordinator = Coordinator(Store(tmp_path), aether)
    coordinator.create_vco({"id": "server"})
    aether.job_status = "completed"
    coordinator.overview()
    result = coordinator.action("server", "snapshot")
    capsule = coordinator.store.rows("capsules")[0]
    assert result["result"]["name"] == "snap-1"
    assert capsule["kind"] == "aether-backend-snapshot-reference"
    assert capsule["backend_ref"] == "snap-1"


def test_unknown_vco_and_non_allowlisted_action_fail_closed(tmp_path):
    coordinator = Coordinator(Store(tmp_path), FakeAether())
    with pytest.raises(MVCFError):
        coordinator.action("unknown", "start")
    with pytest.raises(MVCFError):
        coordinator.action("default", "delete")


def test_aether_client_rejects_non_api_paths():
    client = AetherClient("http://127.0.0.1:8787", "x" * 32)
    with pytest.raises(MVCFError):
        client.request("/etc/passwd")


def test_ui_uses_external_script_for_aether_content_security_policy():
    from pathlib import Path

    page = Path(__file__).resolve().parents[1] / "ui" / "mvcf-x2" / "index.html"
    content = page.read_text(encoding="utf-8")
    assert '<script src="/ui/mvcf-x2/app.js" defer></script>' in content
    assert "<script>" not in content


def test_aether_api_url_must_be_loopback():
    assert _validate_local_aether_url("http://localhost:8787/") == "http://localhost:8787"
    with pytest.raises(MVCFError):
        _validate_local_aether_url("http://example.com:8787")


def test_mvcf_audit_chain_records_metadata_operations(tmp_path):
    coordinator = Coordinator(Store(tmp_path), FakeAether())
    coordinator.create_vco({"id": "audit-vco"})
    lane = coordinator.create_lane({"vco_id": "audit-vco"})
    coordinator.revoke_lane(lane["lane_id"])
    events = coordinator.store.rows("audit_events")
    assert [event["event"] for event in reversed(events)] == [
        "vco_registered",
        "vco_provisioning_requested",
        "presence_lane_created",
        "presence_lane_revoked",
    ]
    oldest = list(reversed(events))
    assert oldest[0]["previous_signature"] == ""
    assert oldest[1]["previous_signature"] == oldest[0]["signature"]
    assert oldest[2]["previous_signature"] == oldest[1]["signature"]
    assert oldest[3]["previous_signature"] == oldest[2]["signature"]


def test_overview_marks_vco_ready_only_after_aether_job_completes(tmp_path):
    aether = FakeAether()
    coordinator = Coordinator(Store(tmp_path), aether)
    coordinator.create_vco({"id": "desktop", "role": "desktop"})
    aether.job_status = "completed"
    overview = coordinator.overview()
    assert overview["vcos"][0]["state"] == "ready"
    assert overview["vcos"][0]["provision_status"] == "completed"
    assert coordinator.store.rows("vcos")[0]["state"] == "ready"


def test_arm64_vco_rejected_on_non_arm_host(tmp_path):
    aether = FakeAether()
    aether.host_machine = "x86_64"
    with pytest.raises(MVCFError, match="AArch64"):
        Coordinator(Store(tmp_path), aether).create_vco({"id": "wrong-arch"})
    assert not any(path == "/api/jobs" for path, _ in aether.calls)


def test_sandbox_vco_uses_existing_aether_isolation_policy(tmp_path):
    aether = FakeAether()
    Coordinator(Store(tmp_path), aether).create_vco({"id": "sandbox", "role": "sandbox"})
    machine = aether.calls[1][1]["machine"]
    assert machine["features"] == {"network": "isolated"}
    assert machine["policy"] == "sandbox"


def test_failed_machine_plan_leaves_audited_failed_vco_record(tmp_path):
    aether = FakeAether()
    aether.plan_blocked = ["not enough disk"]
    coordinator = Coordinator(Store(tmp_path), aether)
    with pytest.raises(MVCFError, match="not enough disk"):
        coordinator.create_vco({"id": "blocked"})
    assert coordinator.store.rows("vcos")[0]["state"] == "provision_failed"
    assert coordinator.store.rows("audit_events")[0]["event"] == "vco_provisioning_failed"


def test_mvcf_operations_script_has_valid_javascript_syntax():
    from pathlib import Path

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is unavailable")
    script = Path(__file__).resolve().parents[1] / "ui" / "mvcf-x2" / "app.js"
    subprocess.run([node, "--check", str(script)], check=True, capture_output=True, text=True)


def test_mvcf_workspace_uses_same_origin_companion_and_preserves_aether_csp():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    page = (root / "ui" / "mvcf-x2" / "index.html").read_text(encoding="utf-8")
    script = (root / "ui" / "mvcf-x2" / "app.js").read_text(encoding="utf-8")
    service = (root / "src" / "mvcf_x2" / "service.py").read_text(encoding="utf-8")
    assert "http://127.0.0.1:8790/ui/mvcf-x2/" in page
    assert "endpoint.origin!==location.origin" in script
    assert "connect-src 'self'" in service
