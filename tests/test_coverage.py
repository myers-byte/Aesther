from aether.coverage import coverage

def test_coverage_matrix_is_evidence_based_and_complete():
    report = coverage()
    assert report["total"] == len(report["features"])
    assert report["total"] >= 30
    assert {"implemented", "partial", "not_implemented", "hardware_gated"} <= set(report["counts"])
    names = [feature["name"] for feature in report["features"]]
    assert len(names) == len(set(names)), "coverage catalogue must not contain duplicate features"
    names = set(names)
    assert {"QEMU TCG fallback", "PREEMPT_RT kernel", "Control-center dashboard",
            "VFIO GPU passthrough", "Authenticated UI operations",
            "Cloud Hypervisor", "Firecracker microVM",
            "Verified AI model registry and signing",
            "Transactional OSTree/RAUC updates",
            "Secure Boot, signed UKI and dm-verity",
            "OSTree/RAUC updates"} <= names
    assert "Transactional OSTree/RAUC updates" not in names
    assert all(feature["evidence"] for feature in report["features"])
