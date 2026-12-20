from aether.realm_fabric import AdaptiveRealmFabric


def evidence(**available):
    names = (
        "qemu-kvm", "qemu-tcg", "cloud-hypervisor", "firecracker",
        "kubevirt", "kata", "gvisor", "oci", "wasmtime", "native-capsule",
    )
    return {
        "schema": "aether.realm.fabric.v1",
        "candidates": {name: bool(available.get(name, False)) for name in names},
    }


def test_microvm_prefers_kvm_then_tcg_and_never_starts_a_guest(tmp_path):
    fabric = AdaptiveRealmFabric(executable_lookup=lambda _: None, kvm_path=tmp_path / "kvm")
    observed = fabric.observe(
        inventory={"backends": []},
        host={"machine": "x86_64", "cpu_count": 8},
        resources={"memory": {}, "cpu": {}},
        guest_image_ready=True,
    )
    assert observed["candidates"]["qemu-kvm"] is False
    assert observed["candidates"]["qemu-tcg"] is False
    plan = fabric.plan(evidence(**{"qemu-tcg": True, "qemu-kvm": True}))
    assert plan["backend"] == "qemu-kvm"
    assert plan["execution"] == "not_started"
    assert plan["host_mutation"] is False
    assert plan["lifecycle_dispatch"] is False


def test_hardware_accelerated_backends_precede_tcg_fallback():
    fabric = AdaptiveRealmFabric(executable_lookup=lambda _: None)
    observed = evidence(**{"qemu-tcg": True, "cloud-hypervisor": True, "firecracker": True})
    plan = fabric.plan(observed, isolation="microvm", allow_fallback=False)
    assert plan["backend"] == "cloud-hypervisor"
    assert plan["isolation_boundary"] == "hardware_virtual_machine"
    assert plan["execution"] == "not_started"


def test_tcg_is_selected_only_when_guest_image_and_qemu_are_observed(tmp_path):
    lookup = lambda name: "/usr/bin/qemu" if name == "qemu-system-x86_64" else None
    fabric = AdaptiveRealmFabric(executable_lookup=lookup, kvm_path=tmp_path / "absent-kvm")
    no_image = fabric.observe(host={"machine": "x86_64"}, guest_image_ready=False)
    assert no_image["candidates"]["qemu-tcg"] is False
    with_image = fabric.observe(host={"machine": "x86_64"}, guest_image_ready=True)
    assert with_image["candidates"]["qemu-tcg"] is True


def test_container_and_wasm_candidates_require_actual_executables(tmp_path):
    lookup = lambda name: "/usr/bin/podman" if name == "podman" else None
    fabric = AdaptiveRealmFabric(executable_lookup=lookup, kvm_path=tmp_path / "absent-kvm")
    observed = fabric.observe()
    assert observed["candidates"]["oci"] is True
    assert observed["candidates"]["kata"] is False
    assert observed["candidates"]["gvisor"] is False
    assert observed["candidates"]["wasmtime"] is False
    assert observed["details"]["oci"]["daemon_or_service_probed"] is False


def test_kubevirt_uses_existing_inventory_and_does_not_adopt_lifecycle():
    fabric = AdaptiveRealmFabric(executable_lookup=lambda _: None)
    observed = fabric.observe(inventory={"backends": [
        {"id": "kubevirt", "available": True}
    ]})
    plan = fabric.plan(observed, isolation="microvm", allow_fallback=False)
    assert plan["backend"] == "kubevirt"
    assert plan["lifecycle_dispatch"] is False
    assert plan["host_mutation"] is False


def test_fallback_is_explicit_and_no_backend_fails_closed():
    fabric = AdaptiveRealmFabric(executable_lookup=lambda _: None)
    observed = fabric.observe()
    no_fallback = fabric.plan(observed, isolation="microvm", allow_fallback=False)
    with_fallback = fabric.plan(observed, isolation="microvm", allow_fallback=True)
    assert no_fallback["status"] == "not_admitted"
    assert with_fallback["backend"] == "native-capsule"
    assert with_fallback["isolation_boundary"] == "in_process_cooperative"


def test_invalid_isolation_is_rejected():
    fabric = AdaptiveRealmFabric(executable_lookup=lambda _: None)
    try:
        fabric.plan(evidence(), isolation="host-root")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid isolation was accepted")


def test_api_exposes_fabric_as_observation_only():
    from pathlib import Path
    api = Path(__file__).resolve().parents[1] / "src/aether/api.py"
    source = api.read_text()
    assert 'if path=="/api/realm-fabric":' in source
    assert "fabric.observe(" in source
    assert "fabric.plan(observed" in source
    assert '"host_mutation": False' in source


def test_firecracker_requires_kernel_and_rootfs_artifacts():
    fabric = AdaptiveRealmFabric(
        executable_lookup=lambda name: "/usr/bin/firecracker" if name == "firecracker" else None,
        kvm_path="/dev/nonexistent-super-test-kvm",
    )
    observed = fabric.observe(backend_artifacts={"firecracker_guest_ready": False})
    assert observed["candidates"]["firecracker"] is False
    assert observed["details"]["firecracker"]["guest_artifacts_ready"] is False


def test_cloud_hypervisor_requires_its_own_preflight_evidence():
    fabric = AdaptiveRealmFabric(
        executable_lookup=lambda name: "/usr/bin/cloud-hypervisor" if name == "cloud-hypervisor" else None,
        kvm_path="/dev/nonexistent-super-test-kvm",
    )
    observed = fabric.observe(
        inventory={"backends": [{"id": "cloud-hypervisor", "available": False}]},
        guest_image_ready=True,
    )
    assert observed["candidates"]["cloud-hypervisor"] is False
