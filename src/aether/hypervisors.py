"""Read-only normalized inventory contract across AETHER VM backends.

This module unifies observation, not ownership or lifecycle control. QEMU
VMFleet remains authoritative for AETHER-managed local guests; libvirt and
KubeVirt retain their independent control planes. Cloud Hypervisor and
Firecracker are reported as standalone launch capabilities until managed
lifecycle adapters pass their acceptance gates.
"""

import os
import shutil
from pathlib import Path

CONTRACT_VERSION = "aether.hypervisor.inventory.v1"


def _backend(backend_id, kind, authority, available, instances, capabilities, reason=None, control="read_only"):
    return {
        "id": backend_id,
        "kind": kind,
        "lifecycle_authority": authority,
        "available": bool(available),
        "control": control,
        "instances": instances,
        "capabilities": capabilities,
        "reason": reason,
    }


class HypervisorInventory:
    """Aggregate bounded backend observations into one stable API contract."""

    def __init__(self, vmfleet, libvirt, kubevirt, cloud_hypervisor=None):
        self.vmfleet = vmfleet
        self.libvirt = libvirt
        self.kubevirt = kubevirt
        self.cloud_hypervisor = cloud_hypervisor

    def snapshot(self):
        backends = []

        try:
            fleet = self.vmfleet.list_instances()
            qemu_instances = []
            for item in fleet.get("instances", []):
                qemu_instances.append(
                    {
                        "id": str(item.get("id", "")),
                        "name": str(item.get("id", "")),
                        "state": item.get("status", "unknown"),
                        "ownership": "aether_managed",
                        "resources": {
                            "memory_mib": item.get("memory_mib"),
                            "vcpus": item.get("cpus"),
                        },
                        "details": {
                            "accelerator": item.get("accelerator"),
                            "boot_mode": item.get("boot_mode"),
                            "disk": item.get("disk"),
                        },
                    }
                )
            backends.append(
                _backend(
                    "qemu-vmfleet",
                    "qemu",
                    "aether_vmfleet",
                    True,
                    qemu_instances,
                    [
                        "inventory",
                        "create",
                        "start",
                        "pause",
                        "resume",
                        "stop",
                        "snapshot",
                        "restore",
                        "qmp-inspection",
                        "serial-log",
                        "guest-agent-read-only",
                    ],
                    control="operator_authenticated",
                )
            )
        except Exception as error:
            backends.append(
                _backend(
                    "qemu-vmfleet",
                    "qemu",
                    "aether_vmfleet",
                    False,
                    [],
                    ["inventory"],
                    reason="QEMU fleet inventory unavailable: " + str(error),
                    control="operator_authenticated",
                )
            )

        try:
            observed = self.libvirt.snapshot()
            domains = []
            for item in observed.get("domains", []):
                domains.append(
                    {
                        "id": item.get("uuid"),
                        "name": item.get("name", "unknown"),
                        "state": item.get("state", "unknown"),
                        "ownership": "external_libvirt",
                        "resources": {
                            "memory_mib": item.get("max_memory_mib"),
                            "vcpus": item.get("vcpus"),
                        },
                        "details": {
                            "persistent": item.get("persistent"),
                            "autostart": item.get("autostart"),
                        },
                    }
                )
            backends.append(
                _backend(
                    "libvirt-observer",
                    "libvirt",
                    "external_libvirt",
                    observed.get("available", False),
                    domains,
                    ["read-only-inventory", "domain-metadata"],
                    reason=observed.get("reason"),
                )
            )
        except Exception as error:
            backends.append(
                _backend(
                    "libvirt-observer",
                    "libvirt",
                    "external_libvirt",
                    False,
                    [],
                    ["read-only-inventory"],
                    reason="Libvirt observation unavailable: " + str(error),
                )
            )

        try:
            observed = self.kubevirt.status()
            instances = []
            if observed.get("name"):
                instances.append(
                    {
                        "id": observed.get("name"),
                        "name": observed.get("name"),
                        "state": observed.get("vmi_phase") or observed.get("vm_phase") or "unknown",
                        "ownership": "external_kubevirt",
                        "resources": {},
                        "details": {
                            "namespace": observed.get("namespace"),
                            "ready": observed.get("ready"),
                            "node_name": observed.get("node_name"),
                            "ip_address": observed.get("ip_address"),
                            "data_volumes": observed.get("data_volumes", []),
                        },
                    }
                )
            backends.append(
                _backend(
                    "kubevirt",
                    "kubevirt",
                    "kubevirt_cluster",
                    observed.get("available", False),
                    instances,
                    ["read-only-inventory", "start", "stop", "conditional-migrate"],
                    reason=observed.get("reason"),
                    control="operator_authenticated",
                )
            )
        except Exception as error:
            backends.append(
                _backend(
                    "kubevirt",
                    "kubevirt",
                    "kubevirt_cluster",
                    False,
                    [],
                    ["read-only-inventory"],
                    reason="KubeVirt observation unavailable: " + str(error),
                    control="operator_authenticated",
                )
            )

        # Cloud Hypervisor is process-owned by its dedicated adapter.
        # Firecracker remains a standalone launcher until its lifecycle contract
        # and acceptance suite are implemented.
        if self.cloud_hypervisor is not None:
            try:
                preflight = self.cloud_hypervisor.preflight()
                state = self.cloud_hypervisor.status()
                instances = []
                if state.get("status") != "stopped":
                    instances.append(
                        {
                            "id": "cloud-hypervisor",
                            "name": "cloud-hypervisor",
                            "state": state.get("status", "unknown"),
                            "ownership": "aether_managed",
                            "resources": {
                                "memory_mib": state.get("memory_mib"),
                                "vcpus": state.get("cpus"),
                            },
                            "details": {
                                "pid": state.get("pid"),
                                "kernel": state.get("kernel"),
                                "rootfs": state.get("rootfs"),
                                "api_info": state.get("api_info"),
                            },
                        }
                    )
                backends.append(
                    _backend(
                        "cloud-hypervisor",
                        "cloud-hypervisor",
                        "aether_cloud_hypervisor",
                        preflight.get("ready", False),
                        instances,
                        (
                            ["inventory", "create", "start", "pause", "resume", "stop", "reconcile"]
                            if preflight.get("ready")
                            else ["inventory", "preflight"]
                        ),
                        reason=state.get("reason") or preflight.get("reason"),
                        control="operator_authenticated",
                    )
                )
            except Exception as error:
                backends.append(
                    _backend(
                        "cloud-hypervisor",
                        "cloud-hypervisor",
                        "aether_cloud_hypervisor",
                        False,
                        [],
                        ["inventory"],
                        reason="Cloud Hypervisor adapter unavailable: " + str(error),
                        control="operator_authenticated",
                    )
                )
        else:
            kvm_available = Path("/dev/kvm").is_char_device() and os.access("/dev/kvm", os.R_OK | os.W_OK)
            executable = shutil.which("cloud-hypervisor")
            ready = bool(executable and kvm_available)
            reason = (
                None
                if ready
                else (
                    "Cloud Hypervisor executable is not installed"
                    if not executable
                    else "Cloud Hypervisor requires accessible /dev/kvm"
                )
            )
            backends.append(
                _backend(
                    "cloud-hypervisor",
                    "cloud-hypervisor",
                    "operator_managed_standalone",
                    ready,
                    [],
                    ["standalone-launcher"] if ready else ["preflight"],
                    reason=reason,
                    control="operator_cli_only",
                )
            )

        executable = shutil.which("firecracker")
        kvm_available = Path("/dev/kvm").is_char_device() and os.access("/dev/kvm", os.R_OK | os.W_OK)
        ready = bool(executable and kvm_available)
        reason = (
            None
            if ready
            else (
                "Firecracker executable is not installed"
                if not executable
                else "Firecracker requires accessible /dev/kvm"
            )
        )
        backends.append(
            _backend(
                "firecracker",
                "firecracker",
                "operator_managed_standalone",
                ready,
                [],
                ["standalone-launcher"] if ready else ["preflight"],
                reason=reason,
                control="operator_cli_only",
            )
        )

        return {
            "schema": CONTRACT_VERSION,
            "observation_only": True,
            "backends": backends,
            "boundaries": {
                "no_cross_backend_adoption": True,
                "no_implicit_lifecycle_routing": True,
                "qemu_vmfleet_is_local_authority": True,
                "external_backends_keep_their_own_authority": True,
                "cloud_hypervisor_managed_adapter": "integrated"
                if self.cloud_hypervisor is not None
                else "not_integrated",
                "firecracker_managed_adapter": "not_integrated",
                "standalone_launchers_are_not_fleet_managed": True,
            },
        }
