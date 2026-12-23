from pathlib import Path

from aether.kubevirt import KubeVirtClient, KubeVirtError


def test_client_rejects_untrusted_resource_path_components(monkeypatch):
    for kwargs in ({"namespace": "../default"}, {"vm_name": "aetheros-desktop/other"}):
        try:
            KubeVirtClient(**kwargs)
            raise AssertionError("unsafe Kubernetes resource path must be rejected")
        except KubeVirtError as error:
            assert "valid Kubernetes" in str(error)


def test_client_rejects_invalid_api_port(monkeypatch):
    monkeypatch.setenv("KUBERNETES_SERVICE_PORT_HTTPS", "443/path")
    try:
        KubeVirtClient()
        raise AssertionError("invalid Kubernetes API port must be rejected")
    except KubeVirtError as error:
        assert "port" in str(error)


def test_client_formats_ipv6_api_authority(monkeypatch):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "::1")
    client = KubeVirtClient()
    assert client.authority == "[::1]"


def test_client_reports_unconfigured_without_projected_service_account(tmp_path, monkeypatch):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("AETHER_K8S_TOKEN_FILE", str(tmp_path / "missing-token"))
    monkeypatch.setenv("AETHER_K8S_CA_FILE", str(tmp_path / "missing-ca"))
    status = KubeVirtClient().status()
    assert status["configured"] is False
    assert status["available"] is False


def test_status_reads_only_the_allowlisted_vm_and_data_volumes(tmp_path, monkeypatch):
    token = tmp_path / "token"
    ca = tmp_path / "ca.crt"
    token.write_text("test-token", encoding="utf-8")
    ca.write_text("test-ca", encoding="utf-8")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("AETHER_K8S_TOKEN_FILE", str(token))
    monkeypatch.setenv("AETHER_K8S_CA_FILE", str(ca))
    client = KubeVirtClient()
    calls = []

    def fake_request(path, method="GET", payload=None):
        calls.append((path, method, payload))
        if "/virtualmachines/" in path:
            return {"spec": {"runStrategy": "Manual"}, "status": {"printableStatus": "Running"}}
        if "/virtualmachineinstances/" in path:
            return {
                "status": {
                    "phase": "Running",
                    "nodeName": "kvm-node",
                    "conditions": [{"type": "Ready", "status": "True"}],
                    "interfaces": [{"ipAddress": "10.42.0.9"}],
                }
            }
        return {"status": {"phase": "Succeeded"}}

    monkeypatch.setattr(client, "_request", fake_request)
    status = client.status()
    assert status["available"] is True
    assert status["vm_phase"] == "Running"
    assert status["vmi_phase"] == "Running"
    assert status["ready"] is True
    assert status["node_name"] == "kvm-node"
    assert status["ip_address"] == "10.42.0.9"
    assert [v["phase"] for v in status["data_volumes"]] == ["Succeeded", "Succeeded"]
    assert all(method == "GET" for _, method, _ in calls)
    assert all("aetheros-desktop" in path or "aetheros-" in path for path, _, _ in calls)


def test_start_and_stop_use_kubevirt_subresource_put(tmp_path, monkeypatch):
    token = tmp_path / "token"
    ca = tmp_path / "ca.crt"
    token.write_text("test-token", encoding="utf-8")
    ca.write_text("test-ca", encoding="utf-8")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("AETHER_K8S_TOKEN_FILE", str(token))
    monkeypatch.setenv("AETHER_K8S_CA_FILE", str(ca))
    client = KubeVirtClient()
    calls = []
    monkeypatch.setattr(
        client,
        "_request",
        lambda path, method="GET", payload=None: calls.append((path, method, payload)) or {"ok": True},
    )
    assert client.start() == {"ok": True}
    assert client.stop() == {"ok": True}
    assert calls[0][1] == "PUT" and calls[0][0].endswith("/start")
    assert calls[0][2]["kind"] == "StartOptions"
    assert calls[1][1] == "PUT" and calls[1][0].endswith("/stop")
    assert calls[1][2]["kind"] == "StopOptions"


def test_rbac_is_limited_to_vm_status_and_start_stop():
    root = Path(__file__).resolve().parents[1]
    docs = [
        item
        for item in __import__("yaml").safe_load_all(
            (root / "k8s/kubevirt/aether-control-rbac.yaml").read_text(encoding="utf-8")
        )
        if item
    ]
    role = next(item for item in docs if item["kind"] == "Role")
    assert role["metadata"]["namespace"] == "aether-vms"
    assert all(rule["verbs"] != ["*"] and rule["resources"] != ["*"] for rule in role["rules"])
    assert role["rules"][0]["resourceNames"] == ["aetheros-desktop"]
    assert role["rules"][1]["resourceNames"] == ["aetheros-live-iso", "aetheros-persistence"]
    assert role["rules"][2]["resourceNames"] == ["aetheros-desktop"]
    assert role["rules"][-1]["resources"] == [
        "virtualmachines/start",
        "virtualmachines/stop",
        "virtualmachines/migrate",
    ]
    binding = next(item for item in docs if item["kind"] == "RoleBinding")
    assert binding["subjects"][0]["namespace"] == "aether-system"


def test_migration_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("AETHER_KUBEVIRT_MIGRATION_ENABLED", raising=False)
    client = KubeVirtClient()
    assert client.migration_enabled is False
    try:
        client.migrate()
        raise AssertionError("migration must remain gated by default")
    except KubeVirtError as error:
        assert error.status == 409
        assert "shared RWX storage" in str(error)


def test_migrate_uses_kubevirt_migrate_subresource(tmp_path, monkeypatch):
    monkeypatch.setenv("AETHER_KUBEVIRT_MIGRATION_ENABLED", "1")
    token = tmp_path / "token"
    ca = tmp_path / "ca.crt"
    token.write_text("test-token", encoding="utf-8")
    ca.write_text("test-ca", encoding="utf-8")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("AETHER_K8S_TOKEN_FILE", str(token))
    monkeypatch.setenv("AETHER_K8S_CA_FILE", str(ca))
    client = KubeVirtClient()
    calls = []
    monkeypatch.setattr(
        client,
        "_request",
        lambda path, method="GET", payload=None: calls.append((path, method, payload)) or {"ok": True},
    )
    assert client.migrate() == {"ok": True}
    assert calls[0][1] == "PUT" and calls[0][0].endswith("/migrate")
    assert calls[0][2]["kind"] == "MigrateOptions"


def test_http_errors_are_reported_with_status_and_detail(tmp_path, monkeypatch):
    import io
    import urllib.error

    token, ca = tmp_path / "token", tmp_path / "ca"
    token.write_text("t")
    ca.write_text("ca")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("AETHER_K8S_TOKEN_FILE", str(token))
    monkeypatch.setenv("AETHER_K8S_CA_FILE", str(ca))
    monkeypatch.setattr("ssl.create_default_context", lambda **_: None)

    def forbidden(*_args, **_kwargs):
        raise urllib.error.HTTPError("https://x", 403, "Forbidden", {}, io.BytesIO(b'{"message": "denied"}'))

    monkeypatch.setattr("urllib.request.urlopen", forbidden)
    try:
        KubeVirtClient().start()
        raise AssertionError("an HTTP error must be raised")
    except KubeVirtError as error:
        assert str(error) == "Kubernetes API returned HTTP 403: denied"
        assert error.status == 403
