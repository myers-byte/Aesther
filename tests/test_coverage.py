from aether.coverage import coverage

def test_coverage_matrix_is_evidence_based_and_complete():
    report = coverage()
    assert report["total"] == len(report["features"])
    assert report["total"] >= 30
    assert {"implemented", "partial", "not_implemented", "hardware_gated"} <= set(report["counts"])
    names = {feature["name"] for feature in report["features"]}
    assert {"QEMU TCG fallback", "PREEMPT_RT kernel", "Control-center dashboard",
            "VFIO GPU passthrough", "Authenticated UI operations"} <= names
    assert all(feature["evidence"] for feature in report["features"])
