from aether.architecture import registry

def test_registry_has_twenty_core_planes_and_twenty_extensions():
    r=registry()
    assert r["counts"] == {"core_planes": 20, "additional_technologies": 20}
    assert len({p["id"] for p in r["planes"]}) == 20
    assert all(p["state"] == "capability-gated" for p in r["planes"])
    assert {x["name"] for x in r["additional_technologies"]} >= {"Kata Containers", "gVisor", "Wasmtime", "K3s"}

