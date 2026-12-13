from aether.hypervisors import HypervisorInventory, CONTRACT_VERSION


class FakeFleet:
    def list_instances(self):
        return {"instances": [{
            "id": "default", "status": "running", "memory_mib": 2048,
            "cpus": 2, "accelerator": "tcg", "boot_mode": "disk",
            "disk": "/vms/default.qcow2",
        }]}


class FakeLibvirt:
    def snapshot(self):
        return {"available": True, "domains": [{
            "uuid": "11111111-1111-1111-1111-111111111111",
            "name": "external", "state": "running", "max_memory_mib": 4096,
            "vcpus": 4, "persistent": True, "autostart": False,
        }]}


class FakeKubeVirt:
    def status(self):
        return {"configured": True, "available": True,
                "name": "cluster-guest", "namespace": "aether-vm",
                "vm_phase": "Running", "vmi_phase": "Running",
                "ready": True, "node_name": "node-a",
                "ip_address": "10.0.0.12",
                "data_volumes": [{"name": "root", "phase": "Succeeded"}]}


def test_inventory_normalizes_backends_without_collapsing_ownership():
    result = HypervisorInventory(FakeFleet(), FakeLibvirt(), FakeKubeVirt()).snapshot()
    assert result["schema"] == CONTRACT_VERSION
    assert result["observation_only"] is True
    assert [item["id"] for item in result["backends"]] == [
        "qemu-vmfleet", "libvirt-observer", "kubevirt"]
    qemu, libvirt, kubevirt = result["backends"]
    assert qemu["instances"][0]["ownership"] == "aether_managed"
    assert libvirt["instances"][0]["ownership"] == "external_libvirt"
    assert kubevirt["instances"][0]["ownership"] == "external_kubevirt"
    assert result["boundaries"]["no_cross_backend_adoption"] is True
    assert result["boundaries"]["cloud_hypervisor_adapter"] == "not_integrated"


def test_inventory_fails_each_backend_independently():
    class Broken:
        def list_instances(self):
            raise RuntimeError("fleet unavailable")
        def snapshot(self):
            raise RuntimeError("probe unavailable")
        def status(self):
            raise RuntimeError("cluster unavailable")

    result = HypervisorInventory(Broken(), Broken(), Broken()).snapshot()
    assert all(not backend["available"] for backend in result["backends"])
    assert all(backend["instances"] == [] for backend in result["backends"])
    assert len(result["backends"]) == 3
