from aether.hypervisors import CONTRACT_VERSION, HypervisorInventory


class FakeFleet:
    def list_instances(self):
        return {
            "instances": [
                {
                    "id": "default",
                    "status": "running",
                    "memory_mib": 2048,
                    "cpus": 2,
                    "accelerator": "tcg",
                    "boot_mode": "disk",
                    "disk": "/vms/default.qcow2",
                }
            ]
        }


class FakeLibvirt:
    def snapshot(self):
        return {
            "available": True,
            "domains": [
                {
                    "uuid": "11111111-1111-1111-1111-111111111111",
                    "name": "external",
                    "state": "running",
                    "max_memory_mib": 4096,
                    "vcpus": 4,
                    "persistent": True,
                    "autostart": False,
                }
            ],
        }


class FakeKubeVirt:
    def status(self):
        return {
            "configured": True,
            "available": True,
            "name": "cluster-guest",
            "namespace": "aether-vm",
            "vm_phase": "Running",
            "vmi_phase": "Running",
            "ready": True,
            "node_name": "node-a",
            "ip_address": "10.0.0.12",
            "data_volumes": [{"name": "root", "phase": "Succeeded"}],
        }


def test_inventory_normalizes_backends_without_collapsing_ownership():
    result = HypervisorInventory(FakeFleet(), FakeLibvirt(), FakeKubeVirt()).snapshot()
    assert result["schema"] == CONTRACT_VERSION
    assert result["observation_only"] is True
    assert [item["id"] for item in result["backends"]] == [
        "qemu-vmfleet",
        "libvirt-observer",
        "kubevirt",
        "cloud-hypervisor",
        "firecracker",
    ]
    qemu, libvirt, kubevirt = result["backends"][:3]
    assert qemu["instances"][0]["ownership"] == "aether_managed"
    assert libvirt["instances"][0]["ownership"] == "external_libvirt"
    assert kubevirt["instances"][0]["ownership"] == "external_kubevirt"
    assert result["boundaries"]["no_cross_backend_adoption"] is True
    assert result["boundaries"]["cloud_hypervisor_managed_adapter"] == "not_integrated"
    assert result["boundaries"]["standalone_launchers_are_not_fleet_managed"] is True


def test_inventory_fails_each_backend_independently():
    class Broken:
        def list_instances(self):
            raise RuntimeError("fleet unavailable")

        def snapshot(self):
            raise RuntimeError("probe unavailable")

        def status(self):
            raise RuntimeError("cluster unavailable")

    result = HypervisorInventory(Broken(), Broken(), Broken()).snapshot()
    assert all(not backend["available"] for backend in result["backends"][:3])
    assert all(backend["instances"] == [] for backend in result["backends"])
    assert len(result["backends"]) == 5


def test_optional_hypervisor_launchers_require_binary_and_kvm(tmp_path, monkeypatch):
    from pathlib import Path

    import aether.hypervisors as module

    monkeypatch.setattr(Path, "is_char_device", lambda self: str(self) == "/dev/kvm")
    monkeypatch.setattr(module.os, "access", lambda path, mode: path == "/dev/kvm")
    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/" + name)
    result = HypervisorInventory(FakeFleet(), FakeLibvirt(), FakeKubeVirt()).snapshot()
    cloud, firecracker = result["backends"][-2:]
    assert cloud["available"] is True
    assert firecracker["available"] is True
    assert cloud["control"] == "operator_cli_only"
    assert firecracker["control"] == "operator_cli_only"
    assert cloud["instances"] == firecracker["instances"] == []
    assert "standalone-launcher" in cloud["capabilities"]

    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    result = HypervisorInventory(FakeFleet(), FakeLibvirt(), FakeKubeVirt()).snapshot()
    assert all(not backend["available"] for backend in result["backends"][-2:])
    assert "not installed" in result["backends"][-1]["reason"]


def test_optional_hypervisor_launchers_fail_closed_without_kvm(monkeypatch):
    from pathlib import Path

    import aether.hypervisors as module

    monkeypatch.setattr(Path, "is_char_device", lambda self: False)
    monkeypatch.setattr(module.os, "access", lambda path, mode: True)
    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/" + name)
    result = HypervisorInventory(FakeFleet(), FakeLibvirt(), FakeKubeVirt()).snapshot()
    cloud, firecracker = result["backends"][-2:]
    assert cloud["available"] is False
    assert firecracker["available"] is False
    assert cloud["reason"] == "Cloud Hypervisor requires accessible /dev/kvm"
    assert firecracker["reason"] == "Firecracker requires accessible /dev/kvm"
    assert cloud["capabilities"] == ["preflight"]
    assert firecracker["capabilities"] == ["preflight"]


def test_cloud_hypervisor_managed_adapter_is_reported_with_aether_ownership():
    class ManagedCloudHypervisor:
        binary = "/usr/bin/cloud-hypervisor"

        def status(self):
            return {
                "status": "running",
                "pid": 1234,
                "memory_mib": 2048,
                "cpus": 2,
                "kernel": "/images/vmlinux",
                "rootfs": "/images/rootfs.raw",
            }

        def preflight(self):
            return {"ready": True, "checks": {"binary": True, "kvm": True, "kernel": True, "rootfs": True}}

    result = HypervisorInventory(FakeFleet(), FakeLibvirt(), FakeKubeVirt(), ManagedCloudHypervisor()).snapshot()
    cloud = next(item for item in result["backends"] if item["id"] == "cloud-hypervisor")
    assert cloud["lifecycle_authority"] == "aether_cloud_hypervisor"
    assert cloud["control"] == "operator_authenticated"
    assert cloud["instances"][0]["ownership"] == "aether_managed"
    assert cloud["instances"][0]["resources"] == {"memory_mib": 2048, "vcpus": 2}
    assert "start" in cloud["capabilities"]
    assert result["boundaries"]["cloud_hypervisor_managed_adapter"] == "integrated"
