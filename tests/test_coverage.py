import re
from pathlib import Path

from aether.coverage import coverage
from aether.program import LABELS, PROGRAM, document


def test_coverage_matrix_is_evidence_based_and_complete():
    report = coverage()
    assert report["total"] == len(report["features"])
    assert report["total"] >= 30
    assert {"implemented", "partial", "not_implemented", "hardware_gated"} <= set(report["counts"])
    names = [feature["name"] for feature in report["features"]]
    assert len(names) == len(set(names)), "coverage catalogue must not contain duplicate features"
    names = set(names)
    assert {
        "QEMU TCG fallback",
        "PREEMPT_RT kernel",
        "Control-center dashboard",
        "VFIO GPU passthrough",
        "Authenticated UI operations",
        "Cloud Hypervisor",
        "Firecracker microVM",
        "Verified AI model registry and signing",
        "OSTree/RAUC updates",
        "Secure Boot, signed UKI and dm-verity",
    } <= names
    assert "Transactional OSTree/RAUC updates" not in names
    assert all(feature["evidence"] for feature in report["features"])


def test_the_feature_matrix_is_current_and_claims_point_at_real_files():
    root = Path(__file__).parents[1]
    assert (root / "docs/FEATURE-MATRIX.md").read_text() == document()
    names = [name for _, name, _, _ in PROGRAM]
    assert len(names) == len(set(names))
    for _, name, label, evidence in PROGRAM:
        assert label in LABELS and (evidence or label == "SPEC"), name
        for path in re.findall(r"\b(?:tests|scripts|spec|docs)/[\w./-]+\w", evidence):
            assert (root / path).exists(), path
