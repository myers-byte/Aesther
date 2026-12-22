from aether.architecture import registry


def test_registry_has_twenty_one_core_planes_and_twenty_three_extensions():
    r = registry()
    assert r["counts"] == {"core_planes": 21, "additional_technologies": 23}
    assert len({p["id"] for p in r["planes"]}) == 21
    assert all(p["state"] == "capability-gated" for p in r["planes"])
    assert {x["name"] for x in r["additional_technologies"]} >= {
        "Kata Containers",
        "gVisor",
        "Wasmtime",
        "K3s",
        "libvirt",
    }
