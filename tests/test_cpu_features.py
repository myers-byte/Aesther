from aether.cpu_features import parse_cpuinfo, snapshot


def test_parse_cpuinfo_and_intersect_features_across_allowed_cpus(tmp_path):
    content = """processor : 0
Features : fp asimd asimdhp asimddp aes sve2

processor : 1
Features : fp asimd aes
"""
    path = tmp_path / "cpuinfo"
    path.write_text(content)
    result = snapshot(path, allowed_cpu_ids=[0, 1], architecture="aarch64")
    assert result["common_features"] == ["aes", "asimd", "fp"]
    assert {item["name"] for item in result["recognized_isa"]} == {"NEON/ASIMD", "AES"}
    assert result["heterogeneous_feature_sets"] is True
    assert result["dispatch_policy"] == "common_features_only"
    assert result["execution_dispatch_applied"] is False


def test_x86_feature_labels_include_vector_and_matrix_extensions(tmp_path):
    path = tmp_path / "cpuinfo"
    path.write_text("processor : 0\nflags : fpu sse4_2 avx avx2 avx512f amx_tile amx_int8\n")
    result = snapshot(path, allowed_cpu_ids=[0], architecture="x86_64")
    labels = {item["name"] for item in result["recognized_isa"]}
    assert {"AVX2", "AVX-512F", "AMX-TILE", "AMX-INT8"}.issubset(labels)


def test_feature_discovery_never_invents_or_unions_per_cpu_features(tmp_path):
    path = tmp_path / "cpuinfo"
    path.write_text("processor : 0\nFeatures : asimd sve2\n\nprocessor : 1\nFeatures : asimd\n")
    result = snapshot(path, allowed_cpu_ids=[0, 1], architecture="aarch64")
    assert "sve2" not in result["common_features"]
    assert result["common_features"] == ["asimd"]


def test_global_cpuinfo_features_are_supported(tmp_path):
    path = tmp_path / "cpuinfo"
    path.write_text("Features : fp asimd\n")
    result = snapshot(path, allowed_cpu_ids=[0, 1], architecture="aarch64")
    assert result["common_features"] == ["asimd", "fp"]
    assert result["feature_scope"] == "global_procfs_record"
    assert result["per_cpu_feature_counts"] == {"global": 2}



def test_missing_allowed_cpu_record_fails_closed_on_common_features(tmp_path):
    path = tmp_path / "cpuinfo"
    path.write_text("processor : 0\nFeatures : asimd sve2\n")
    result = snapshot(path, allowed_cpu_ids=[0, 1], architecture="aarch64")
    assert result["common_features"] == []
    assert result["recognized_isa"] == []
    assert result["observed_cpu_ids"] == [0]
    assert result["per_cpu_feature_counts"] == {"0": 2, "1": 0}



def test_empty_allowed_cpu_set_does_not_fall_back_to_all_host_features(tmp_path):
    path = tmp_path / "cpuinfo"
    path.write_text("processor : 0\nFeatures : asimd sve2\n\nprocessor : 1\nFeatures : asimd\n")
    result = snapshot(path, allowed_cpu_ids=[], architecture="aarch64")
    assert result["common_features"] == []
    assert result["recognized_isa"] == []
    assert result["observed_cpu_ids"] == []
    assert result["feature_scope"] == "unavailable"
