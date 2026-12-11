from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_kustomize_includes_all_core_planes():
    content = read("k8s/base/kustomization.yaml")
    for resource in ("namespace.yaml", "control-center.yaml", "nats.yaml", "workers.yaml", "network-policy.yaml"):
        assert f"  - {resource}" in content


def test_control_center_is_internal_and_secret_backed():
    content = read("k8s/base/control-center.yaml")
    assert "type: ClusterIP" in content
    assert "secretKeyRef:" in content
    assert "name: aether-operator" in content
    assert "name: aether-nats" in content
    assert "NATS_AUTH_TOKEN" in content
    assert '^a[0-9a-f]{64}
    assert "tls://aether:$(NATS_AUTH_TOKEN)@" in content
    assert "readOnlyRootFilesystem: true" in content
    assert "AETHER_TLS_CERT" in content and "AETHER_TLS_KEY" in content
    assert "scheme: HTTPS" in content
    assert "aether-control-tls" in content
    assert "automountServiceAccountToken: false" in content
    assert "claimName: aether-state" in content


def test_nats_jetstream_has_persistent_state():
    content = read("k8s/base/nats.yaml")
    assert "jetstream {" in content
    assert "nats:2.15.3-alpine3.22@sha256:558394a23dd3c36f2d3a64b51865fd09908010e80a542cea5e75c2af543ed62a" in content
    assert "volumeClaimTemplates:" in content
    assert "storage: 8Gi" in content
    assert "clusterIP: None" in content


def test_workers_use_internal_nats_and_non_root_security():
    content = read("k8s/base/workers.yaml")
    assert content.count("nats.aether-system.svc.cluster.local:4222") == 2
    assert content.count("runAsNonRoot: true") == 2
    assert content.count("automountServiceAccountToken: false") == 2


def test_deploy_script_refuses_implicit_or_unsafe_setup():
    content = read("scripts/k8s-deploy.sh")
    assert '[[ -n "${AETHER_OPERATOR_TOKEN:-}" ]]' in content
    assert "--from-file=token=" in content
    assert "--from-literal=token=" not in content
    assert "at least 32 characters" in content
    assert "buildah bud" in content
    assert "buildah push" in content
    assert "docker build" in content
    assert "k3s ctr images import" in content
    assert "aether-nats" in content
    assert "openssl x509 -req" in content
    assert "aether-nats-tls" in content
    assert "aether-nats-ca" in content
    assert "nats.ext" in content
    assert "aether-control-tls" in content
    assert "NATS_AUTH_TOKEN" in content
    assert 'apply -k k8s/base' in content
    assert "kubectl" in content
    assert "apply -k k8s/base" in content


def test_docs_distinguish_runtime_from_image_builder():
    content = read("docs/KUBERNETES.md")
    assert "Buildah or Docker is only a local image builder" in content
    assert "managed cloud" in content
    assert "not an HA claim" in content

def test_kubernetes_manifests_parse_and_reference_existing_resources():
    base = ROOT / "k8s/base"
    kustomization = yaml.safe_load((base / "kustomization.yaml").read_text(encoding="utf-8"))
    assert kustomization["kind"] == "Kustomization"
    for resource in kustomization["resources"]:
        path = base / resource
        assert path.is_file()
        documents = [item for item in yaml.safe_load_all(path.read_text(encoding="utf-8")) if item]
        assert documents
        assert all("apiVersion" in item and "kind" in item for item in documents)


def test_deploy_uses_selected_kubeconfig_for_every_cluster_operation():
    content = read("scripts/k8s-deploy.sh")
    assert 'KUBECTL+=(--kubeconfig "$KUBECONFIG")' in content
    assert '"${KUBECTL[@]}" -n aether-system rollout status' in content
    assert "kubectl -n aether-system rollout status" not in content


def test_k3s_bootstrap_is_pinned_and_refuses_existing_cluster_overwrite():
    script = read("scripts/k3s-bootstrap.sh")
    assert 'VERSION="v1.37.3+k3s1"' in script
    assert "08ff1663d3e1aa392785c3d8928a33b296ccb6753037e00b490ce35a9810ec3c" in script
    assert "7bbdc4f00188922273a26ab6309a9faa5ae197bd9665a2c30f9449a51693af84" in script
    assert "sha256sum --check --status" in script
    assert "cluster-init: true" in script
    assert "secrets-encryption: true" in script
    assert "refusing to alter an existing cluster" in script
    assert "systemctl enable --now k3s" in script
    assert "ln -s /usr/local/bin/k3s /usr/local/bin/kubectl" in script


def test_nats_jetstream_requires_generated_authentication_secret():
    nats = read("k8s/base/nats.yaml")
    workers = read("k8s/base/workers.yaml")
    control = read("k8s/base/control-center.yaml")
    assert "authorization {" in nats and "password: $NATS_AUTH_TOKEN" in nats
    assert 'command: ["nats-server"]' in nats
    assert 'args: ["--config", "/etc/nats/nats.conf"]' in nats
    assert "--pass=$(NATS_AUTH_TOKEN)" not in nats
    assert nats.count("name: aether-nats") == 1
    assert workers.count("name: aether-nats") == 2
    assert "tls://aether:$(NATS_AUTH_TOKEN)@nats.aether-system.svc.cluster.local:4222" in control
    assert "AETHER_NATS_CA_FILE" in control
    assert "NATS_CA_FILE" in workers
    assert "ssl.create_default_context(cafile=ca_file)" in read("agents/orchestrator.py")
    assert "ssl.create_default_context(cafile=ca_file)" in read("workers/cpu/worker.py")
    assert "tls {" in nats
    assert "aether-nats-tls" in nats
    assert "tls://aether:$(NATS_AUTH_TOKEN)@" in workers


def test_nats_secret_rotation_restarts_server_before_clients():
    script = read("scripts/k8s-deploy.sh")
    nats_restart = script.index("rollout restart statefulset/nats")
    nats_ready = script.index("rollout status statefulset/nats")
    client_restart = script.index("rollout restart deployment/control-center")
    assert nats_restart < nats_ready < client_restart


def test_control_center_service_and_probes_use_internal_tls():
    docs = [item for item in yaml.safe_load_all(read("k8s/base/control-center.yaml")) if item]
    service = next(item for item in docs if item["kind"] == "Service")
    deployment = next(item for item in docs if item["kind"] == "Deployment")
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert service["spec"]["ports"][0]["name"] == "https"
    assert container["ports"][0]["name"] == "https"
    assert container["readinessProbe"]["httpGet"]["scheme"] == "HTTPS"
    assert container["livenessProbe"]["httpGet"]["scheme"] == "HTTPS"
    assert any(v["name"] == "tls" and v["secret"]["secretName"] == "aether-control-tls"
               for v in deployment["spec"]["template"]["spec"]["volumes"])
 in content
    assert "tls://aether:$(NATS_AUTH_TOKEN)@" in content
    assert "readOnlyRootFilesystem: true" in content
    assert "AETHER_TLS_CERT" in content and "AETHER_TLS_KEY" in content
    assert "scheme: HTTPS" in content
    assert "aether-control-tls" in content
    assert "automountServiceAccountToken: false" in content
    assert "claimName: aether-state" in content


def test_nats_jetstream_has_persistent_state():
    content = read("k8s/base/nats.yaml")
    assert "jetstream {" in content
    assert "nats:2.15.3-alpine3.22@sha256:558394a23dd3c36f2d3a64b51865fd09908010e80a542cea5e75c2af543ed62a" in content
    assert "volumeClaimTemplates:" in content
    assert "storage: 8Gi" in content
    assert "clusterIP: None" in content


def test_workers_use_internal_nats_and_non_root_security():
    content = read("k8s/base/workers.yaml")
    assert content.count("nats.aether-system.svc.cluster.local:4222") == 2
    assert content.count("runAsNonRoot: true") == 2
    assert content.count("automountServiceAccountToken: false") == 2


def test_deploy_script_refuses_implicit_or_unsafe_setup():
    content = read("scripts/k8s-deploy.sh")
    assert '[[ -n "${AETHER_OPERATOR_TOKEN:-}" ]]' in content
    assert "--from-file=token=" in content
    assert "--from-literal=token=" not in content
    assert "at least 32 characters" in content
    assert "buildah bud" in content
    assert "buildah push" in content
    assert "docker build" in content
    assert "k3s ctr images import" in content
    assert "aether-nats" in content
    assert "openssl x509 -req" in content
    assert "aether-nats-tls" in content
    assert "aether-nats-ca" in content
    assert "nats.ext" in content
    assert "aether-control-tls" in content
    assert "NATS_AUTH_TOKEN" in content
    assert 'apply -k k8s/base' in content
    assert "kubectl" in content
    assert "apply -k k8s/base" in content


def test_docs_distinguish_runtime_from_image_builder():
    content = read("docs/KUBERNETES.md")
    assert "Buildah or Docker is only a local image builder" in content
    assert "managed cloud" in content
    assert "not an HA claim" in content

def test_kubernetes_manifests_parse_and_reference_existing_resources():
    base = ROOT / "k8s/base"
    kustomization = yaml.safe_load((base / "kustomization.yaml").read_text(encoding="utf-8"))
    assert kustomization["kind"] == "Kustomization"
    for resource in kustomization["resources"]:
        path = base / resource
        assert path.is_file()
        documents = [item for item in yaml.safe_load_all(path.read_text(encoding="utf-8")) if item]
        assert documents
        assert all("apiVersion" in item and "kind" in item for item in documents)


def test_deploy_uses_selected_kubeconfig_for_every_cluster_operation():
    content = read("scripts/k8s-deploy.sh")
    assert 'KUBECTL+=(--kubeconfig "$KUBECONFIG")' in content
    assert '"${KUBECTL[@]}" -n aether-system rollout status' in content
    assert "kubectl -n aether-system rollout status" not in content


def test_k3s_bootstrap_is_pinned_and_refuses_existing_cluster_overwrite():
    script = read("scripts/k3s-bootstrap.sh")
    assert 'VERSION="v1.37.3+k3s1"' in script
    assert "08ff1663d3e1aa392785c3d8928a33b296ccb6753037e00b490ce35a9810ec3c" in script
    assert "7bbdc4f00188922273a26ab6309a9faa5ae197bd9665a2c30f9449a51693af84" in script
    assert "sha256sum --check --status" in script
    assert "cluster-init: true" in script
    assert "secrets-encryption: true" in script
    assert "refusing to alter an existing cluster" in script
    assert "systemctl enable --now k3s" in script
    assert "ln -s /usr/local/bin/k3s /usr/local/bin/kubectl" in script


def test_nats_jetstream_requires_generated_authentication_secret():
    nats = read("k8s/base/nats.yaml")
    workers = read("k8s/base/workers.yaml")
    control = read("k8s/base/control-center.yaml")
    assert "authorization {" in nats and "password: $NATS_AUTH_TOKEN" in nats
    assert 'command: ["nats-server"]' in nats
    assert 'args: ["--config", "/etc/nats/nats.conf"]' in nats
    assert "--pass=$(NATS_AUTH_TOKEN)" not in nats
    assert nats.count("name: aether-nats") == 1
    assert workers.count("name: aether-nats") == 2
    assert "tls://aether:$(NATS_AUTH_TOKEN)@nats.aether-system.svc.cluster.local:4222" in control
    assert "AETHER_NATS_CA_FILE" in control
    assert "NATS_CA_FILE" in workers
    assert "ssl.create_default_context(cafile=ca_file)" in read("agents/orchestrator.py")
    assert "ssl.create_default_context(cafile=ca_file)" in read("workers/cpu/worker.py")
    assert "tls {" in nats
    assert "aether-nats-tls" in nats
    assert "tls://aether:$(NATS_AUTH_TOKEN)@" in workers


def test_nats_secret_rotation_restarts_server_before_clients():
    script = read("scripts/k8s-deploy.sh")
    nats_restart = script.index("rollout restart statefulset/nats")
    nats_ready = script.index("rollout status statefulset/nats")
    client_restart = script.index("rollout restart deployment/control-center")
    assert nats_restart < nats_ready < client_restart


def test_control_center_service_and_probes_use_internal_tls():
    docs = [item for item in yaml.safe_load_all(read("k8s/base/control-center.yaml")) if item]
    service = next(item for item in docs if item["kind"] == "Service")
    deployment = next(item for item in docs if item["kind"] == "Deployment")
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert service["spec"]["ports"][0]["name"] == "https"
    assert container["ports"][0]["name"] == "https"
    assert container["readinessProbe"]["httpGet"]["scheme"] == "HTTPS"
    assert container["livenessProbe"]["httpGet"]["scheme"] == "HTTPS"
    assert any(v["name"] == "tls" and v["secret"]["secretName"] == "aether-control-tls"
               for v in deployment["spec"]["template"]["spec"]["volumes"])
