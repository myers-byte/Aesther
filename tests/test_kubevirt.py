from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_kubevirt_and_cdi_resources_are_pinned_and_fail_closed():
    install = read("scripts/kubevirt-install.sh")
    assert 'KUBEVIRT_VERSION="${KUBEVIRT_VERSION:-v1.10.0}"' in install
    assert 'CDI_VERSION="${CDI_VERSION:-v1.67.0}"' in install
    assert "/dev/kvm" in install
    assert "useEmulation: false" in read("k8s/kubevirt/kubevirt-cr.yaml")
    assert "1.35–1.37" in install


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


def test_kubevirt_manifests_parse():
    for path in (ROOT / "k8s/kubevirt").glob("*.yaml"):
        docs = [item for item in yaml.safe_load_all(path.read_text(encoding="utf-8")) if item]
        assert docs
        assert all("apiVersion" in item and "kind" in item for item in docs)


def test_kubevirt_verify_script_reports_real_cluster_state():
    script = read("scripts/kubevirt-verify.sh")
    assert "kubectl -n kubevirt get kv kubevirt" in script
    assert "kubectl -n cdi get cdi cdi" in script
    assert "kubectl -n aether-system get vm,vmi,dv,pvc" in script
