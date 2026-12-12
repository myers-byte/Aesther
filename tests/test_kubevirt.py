from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_kubevirt_and_cdi_resources_are_pinned_and_fail_closed():
    install = read("scripts/kubevirt-install.sh")
    assert 'KUBEVIRT_VERSION="v1.10.0"' in install
    assert 'CDI_VERSION="v1.67.0"' in install
    assert "/dev/kvm" in install
    assert "useEmulation: false" in read("k8s/kubevirt/kubevirt-cr.yaml")
    assert "1.35–1.37" in install
    assert "sha256sum --check --status" in install
    assert "ad36ebf8aab206c538e1746e9ac295cb7ac473489dc27b99a6225a17915e9bf2" in install


def test_guest_vm_uses_live_iso_and_persistent_overlay():
    vm = yaml.safe_load(read("k8s/kubevirt/aetheros-vm.yaml"))
    assert vm["kind"] == "VirtualMachine"
    assert vm["spec"]["runStrategy"] == "Manual"
    disks = vm["spec"]["template"]["spec"]["domain"]["devices"]["disks"]
    assert disks[0]["cdrom"]["readonly"] is True
    assert disks[0]["bootOrder"] == 1
    assert disks[1]["disk"]["bus"] == "virtio"
    assert vm["spec"]["template"]["spec"]["domain"]["resources"]["requests"]["memory"] == "6Gi"


def test_kubevirt_guest_script_checks_checksum_and_uploads_both_images():
    script = read("scripts/kubevirt-guest.sh")
    assert "sha256sum -c" in script
    assert "virtctl image-upload dv aetheros-live-iso" in script
    assert "virtctl image-upload dv aetheros-persistence" in script
    assert "virtctl start" in script
    assert "mkfs.ext4 -F -L persistence" in script
    assert "NAMESPACE=aether-vms" in script
    assert "existing ISO DataVolume differs" in script
    assert "Reusing existing persistence DataVolume" in script
    assert "VMI_PHASE" in script
    assert "AETHER_K8S_ACCESS_MODE" in script
    assert "AETHER_CDI_INSECURE" in script
    assert "AETHER_CDI_UPLOAD_PORT must be an available TCP port" in script
    assert "cdi-uploadproxy-server-cert" in script
    assert "SSL_CERT_FILE" in script
    assert "AETHER-CDI-UPLOADPROXY" in script
    assert script.count('--uploadproxy-url="https://cdi-uploadproxy:${UPLOAD_PORT}"') == 2
    assert "https://localhost:" not in script
    assert "--insecure" not in script.split("virtctl image-upload")[1].split("kubectl apply")[0]
    assert "--access-mode=ReadWriteOnce" not in script


def test_kubevirt_manifests_parse():
    for path in (ROOT / "k8s/kubevirt").glob("*.yaml"):
        docs = [item for item in yaml.safe_load_all(path.read_text(encoding="utf-8")) if item]
        assert docs
        assert all("apiVersion" in item and "kind" in item for item in docs)


def test_kubevirt_verify_script_reports_real_cluster_state():
    script = read("scripts/kubevirt-verify.sh")
    assert "kubectl -n kubevirt get kv kubevirt" in script
    assert "kubectl -n cdi get cdi cdi" in script
    assert "kubectl -n aether-vms get vm,vmi,dv,pvc" in script
    assert "KubeVirt API adapter acceptance" in script
    assert "KubeVirtClient().status()" in script
    assert "--cacert \"$TMP/control-ca.crt\"" in script
    assert "curl --silent --show-error --fail" in script
    assert "JetStreamBus()._connect()" in script
    assert "No KVM-schedulable nodes" in script


def test_kubevirt_workloads_are_isolated_from_restricted_application_namespace():
    namespaces = [item for item in yaml.safe_load_all(read("k8s/kubevirt/namespaces.yaml")) if item]
    by_name = {item["metadata"]["name"]: item for item in namespaces}
    assert by_name["kubevirt"]["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "privileged"
    assert by_name["cdi"]["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "baseline"
    assert by_name["aether-vms"]["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "privileged"
    assert by_name["aether-vms"]["metadata"]["labels"]["pod-security.kubernetes.io/audit"] == "restricted"
    policy = yaml.safe_load(read("k8s/kubevirt/vm-network-policy.yaml"))
    assert policy["metadata"]["namespace"] == "aether-vms"
    assert policy["spec"]["ingress"][0]["from"][0]["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] == "kubevirt"


def test_virtctl_binary_install_is_version_and_digest_pinned():
    script = read("scripts/install-virtctl.sh")
    assert "VERSION=v1.10.0" in script
    assert "a46a344917e7131c5bdebcc186804b16127b9b6606525e39beacfbb9e326e737" in script
    assert "sha256sum --check --status" in script


def test_control_center_has_only_projected_service_account_access():
    docs = [item for item in yaml.safe_load_all(read("k8s/base/control-center.yaml")) if item]
    deployment = next(item for item in docs if item["kind"] == "Deployment")
    pod = deployment["spec"]["template"]["spec"]
    assert pod["serviceAccountName"] == "aether-control"
    assert pod["automountServiceAccountToken"] is False
    projected = next(v for v in pod["volumes"] if v["name"] == "kube-api-access")["projected"]["sources"]
    assert any("serviceAccountToken" in item for item in projected)
    assert any("configMap" in item and item["configMap"]["name"] == "kube-root-ca.crt" for item in projected)


def test_control_center_kubevirt_endpoints_are_token_gated_and_ui_connected():
    api = read("src/aether/api.py")
    ui = read("ui/index.html")
    assert 'path=="/api/kubevirt"' in api
    assert '"/api/kubevirt/start"' in api and '"/api/kubevirt/stop"' in api
    assert "if not self._authorized_operator(): return" in api
    assert "refreshKubeVirt()" in ui
    assert "kubevirtAction('start')" in ui and "kubevirtAction('stop')" in ui


def test_kubevirt_migration_is_wired_through_api_and_ui():
    api = read("src/aether/api.py")
    ui = read("ui/index.html")
    rbac = read("k8s/kubevirt/aether-control-rbac.yaml")
    assert "/api/kubevirt/migrate" in api
    assert "migrate" in ui
    assert "virtualmachines/migrate" in rbac


def test_vm_network_policy_allows_only_kubevirt_control_and_same_namespace_migration_traffic():
    policy = yaml.safe_load(read("k8s/kubevirt/vm-network-policy.yaml"))
    allowed = {rule["from"][0]["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] for rule in policy["spec"]["ingress"]}
    assert allowed == {"kubevirt", "aether-vms"}


def test_kubevirt_installer_loads_matching_kvm_modules_before_device_check():
    script = read("scripts/kubevirt-install.sh")
    assert script.index("grep -Eq '(^| )(vmx|svm)") < script.index("modprobe kvm ||")
    assert script.index("modprobe kvm_intel") < script.index('[[ -c /dev/kvm')
    assert script.index("modprobe kvm_amd") < script.index('[[ -c /dev/kvm')
    assert "refusing to enable emulation as a production substitute" in script


def test_kubevirt_dashboard_gates_live_migration_by_operator_capability():
    ui = read("ui/index.html")
    assert 'id="kubevirt-migrate"' in ui
    assert 'migrate.disabled=!(d.migration_enabled===true&&d.configured===true&&d.available===true)' in ui
    assert "two schedulable KVM nodes" in ui
