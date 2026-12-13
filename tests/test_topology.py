from aether.topology import snapshot


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(value), encoding="ascii")


def test_topology_reports_hybrid_capacity_and_cache_sharing(tmp_path):
    root = tmp_path / "devices" / "system"
    _write(root / "cpu" / "online", "0-3")
    for cpu_id in range(4):
        base = root / "cpu" / f"cpu{cpu_id}"
        _write(base / "topology" / "physical_package_id", "0")
        _write(base / "topology" / "core_id", cpu_id // 2)
        _write(base / "topology" / "thread_siblings_list", f"{(cpu_id // 2) * 2}-{(cpu_id // 2) * 2 + 1}")
        _write(base / "cpu_capacity", 1024 if cpu_id < 2 else 512)
        _write(base / "cpufreq" / "cpuinfo_max_freq", 3000000 if cpu_id < 2 else 1800000)
        _write(base / "cache" / "index0" / "level", "1")
        _write(base / "cache" / "index0" / "type", "Data")
        _write(base / "cache" / "index0" / "size", "32K")
        _write(base / "cache" / "index0" / "shared_cpu_list", "0-1" if cpu_id < 2 else "2-3")

    result = snapshot(root, affinity=[0, 2])

    assert result["online_logical_cpus"] == 4
    assert result["allowed_cpu_ids"] == [0, 2]
    assert result["physical_cores_observed"] == 2
    assert result["heterogeneous_capacity_available"] is True
    assert result["capacity_clusters"] == [
        {"capacity": 512, "kind": "lower_capacity", "cpu_ids": [2, 3], "online_count": 2, "allowed_count": 1},
        {"capacity": 1024, "kind": "higher_capacity", "cpu_ids": [0, 1], "online_count": 2, "allowed_count": 1},
    ]
    assert result["scheduling_guidance"]["latency_sensitive_cpu_ids"] == [0, 1]
    assert result["scheduling_guidance"]["background_cpu_ids"] == [2, 3]
    assert result["scheduling_guidance"]["applied"] is False
    assert result["caches"][0]["size_bytes"] == 32768


def test_topology_handles_missing_sysfs_without_inventing_cores(tmp_path):
    result = snapshot(tmp_path, affinity=[])

    assert result["online_cpu_ids"] == []
    assert result["allowed_cpu_ids"] == []
    assert result["physical_cores_observed"] is None
    assert result["heterogeneous_capacity_available"] is False
    assert result["scheduling_guidance"]["applied"] is False


def test_topology_ignores_malformed_online_cpu_list(tmp_path):
    root = tmp_path / "system"
    _write(root / "cpu" / "online", "invalid-range")
    _write(root / "cpu" / "cpu0" / "topology" / "core_id", "0")
    _write(root / "cpu" / "cpu0" / "topology" / "physical_package_id", "0")
    result = snapshot(root, affinity=[0])
    assert result["online_cpu_ids"] == [0]



def test_hybrid_core_type_is_reported_without_guessing_vendor_semantics(tmp_path):
    root = tmp_path / "system"
    _write(root / "cpu" / "online", "0-1")
    for cpu_id, kind in enumerate((1, 2)):
        _write(root / "cpu" / f"cpu{cpu_id}" / "topology" / "core_type", kind)
    result = snapshot(root, affinity=[0, 1])
    assert result["heterogeneous_core_type_available"] is True
    assert result["core_type_clusters"] == [
        {"core_type": 1, "cpu_ids": [0]},
        {"core_type": 2, "cpu_ids": [1]},
    ]
    assert result["scheduling_guidance"]["latency_sensitive_cpu_ids"] == [0, 1]
    assert "without assuming their vendor-specific meaning" in result["scheduling_guidance"]["reason"]
