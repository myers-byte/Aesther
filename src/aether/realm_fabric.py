"""AETHER Adaptive Realm Fabric: read-only backend admission, never lifecycle control.

This host-side planner complements VMFleet and the Android RealmFabric policy.
It only selects a candidate from observed evidence. Existing backend owners retain
all create/start/stop authority; no process, namespace, cgroup or device is changed.
"""

import os
import shutil
from pathlib import Path

CONTRACT = "aether.realm.fabric.v1"

_BACKEND_ORDER = (
    ("qemu-kvm", "microvm", "hardware_virtual_machine"),
    ("cloud-hypervisor", "microvm", "hardware_virtual_machine"),
    ("firecracker", "microvm", "hardware_virtual_machine"),
    ("kubevirt", "microvm", "cluster_virtual_machine"),
    ("qemu-tcg", "microvm", "software_virtual_machine"),
    ("kata", "container", "hardware_virtualized_container"),
    ("gvisor", "container", "userspace_kernel_sandbox"),
    ("oci", "container", "kernel_container"),
    ("wasmtime", "wasm", "wasm_sandbox"),
    ("native-capsule", "capsule", "in_process_cooperative"),
)


def _which(name, lookup):
    try:
        return bool(lookup(name))
    except Exception:
        return False


class AdaptiveRealmFabric:
    """Build deterministic, fail-closed plans from injected read-only evidence."""

    def __init__(self, executable_lookup=None, kvm_path="/dev/kvm"):
        self._which = executable_lookup or shutil.which
        self.kvm_path = Path(kvm_path)

    def observe(self, inventory=None, host=None, resources=None, guest_image_ready=False, backend_artifacts=None):
        inventory = inventory or {}
        host = host or {}
        resources = resources or {}
        backend_artifacts = backend_artifacts or {}
        backends = {
            item.get("id"): item
            for item in inventory.get("backends", [])
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        qemu = _which(
            "qemu-system-" + ("aarch64" if host.get("machine") in ("aarch64", "arm64") else "x86_64"), self._which
        )
        kvm = False
        try:
            kvm = self.kvm_path.is_char_device() and os.access(str(self.kvm_path), os.R_OK | os.W_OK)
        except OSError:
            pass
        cloud = bool(backends.get("cloud-hypervisor", {}).get("available")) and kvm
        firecracker = (
            _which("firecracker", self._which) and kvm and bool(backend_artifacts.get("firecracker_guest_ready"))
        )
        podman = _which("podman", self._which)
        docker = _which("docker", self._which)
        kata = _which("kata-runtime", self._which)
        gvisor = _which("runsc", self._which)
        wasmtime = _which("wasmtime", self._which)
        kube = bool(backends.get("kubevirt", {}).get("available"))

        candidates = {
            "qemu-kvm": qemu and kvm and bool(guest_image_ready),
            "qemu-tcg": qemu and bool(guest_image_ready),
            "cloud-hypervisor": cloud and bool(guest_image_ready),
            "firecracker": firecracker and bool(guest_image_ready),
            "kubevirt": kube,
            "kata": kata and (podman or docker),
            "gvisor": gvisor and (podman or docker),
            "oci": podman or docker,
            "wasmtime": wasmtime,
            "native-capsule": True,
        }
        details = {
            "qemu": {"executable": qemu, "kvm_access": kvm, "guest_image_ready": bool(guest_image_ready)},
            "cloud_hypervisor": {"executable": _which("cloud-hypervisor", self._which), "kvm_access": kvm},
            "firecracker": {
                "executable": _which("firecracker", self._which),
                "kvm_access": kvm,
                "guest_artifacts_ready": bool(backend_artifacts.get("firecracker_guest_ready")),
            },
            "oci": {"podman_cli": podman, "docker_cli": docker, "daemon_or_service_probed": False},
            "kata": {"runtime": kata, "oci_cli": podman or docker},
            "gvisor": {"runtime": gvisor, "oci_cli": podman or docker},
            "wasmtime": {"executable": wasmtime},
            "kubevirt": {"inventory_available": kube},
        }
        return {
            "schema": CONTRACT,
            "observation_only": True,
            "candidates": candidates,
            "details": details,
            "resource_evidence": {
                "host_machine": host.get("machine", "unknown"),
                "logical_cpus": host.get("cpu_count"),
                "memory": resources.get("memory", {}),
                "cpu": resources.get("cpu", {}),
                "enforcement": "not_configured_read_only",
            },
            "boundaries": {
                "lifecycle_dispatch": False,
                "cross_backend_adoption": False,
                "host_mutation": False,
                "backend_owners_retained": True,
            },
        }

    def plan(self, evidence, isolation="microvm", allow_fallback=True):
        if isolation not in ("microvm", "container", "wasm", "capsule", "any"):
            raise ValueError("unsupported isolation class")
        if not isinstance(allow_fallback, bool):
            raise ValueError("allow_fallback must be boolean")
        allowed = {
            "microvm": ("qemu-kvm", "cloud-hypervisor", "firecracker", "kubevirt", "qemu-tcg"),
            "container": ("kata", "gvisor", "oci"),
            "wasm": ("wasmtime",),
            "capsule": ("native-capsule",),
            "any": tuple(item[0] for item in _BACKEND_ORDER),
        }[isolation]
        if allow_fallback and isolation in ("microvm", "container", "wasm"):
            allowed += ("native-capsule",)
        selected = next((name for name in allowed if evidence.get("candidates", {}).get(name)), None)
        return {
            "schema": CONTRACT,
            "status": "candidate_only" if selected else "not_admitted",
            "backend": selected,
            "isolation": next((kind for name, kind, _ in _BACKEND_ORDER if name == selected), "none"),
            "isolation_boundary": next((boundary for name, _, boundary in _BACKEND_ORDER if name == selected), "none"),
            "execution": "not_started",
            "reason": None if selected else "No backend satisfies the requested isolation and observed prerequisites.",
            "host_mutation": False,
            "lifecycle_dispatch": False,
        }
