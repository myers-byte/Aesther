from aether.resources import parse_cpu_set, snapshot


def test_parse_cpu_set_expands_ranges_and_sorts():
    assert parse_cpu_set("0-3,6,8-9") == [0, 1, 2, 3, 6, 8, 9]


def test_snapshot_reports_cgroup_v2_limits_without_writing(tmp_path):
    (tmp_path / "cgroup.controllers").write_text("cpu cpuset memory")
    (tmp_path / "cpuset.cpus.effective").write_text("0-3")
    (tmp_path / "cpu.max").write_text("200000 100000")
    (tmp_path / "memory.max").write_text("1073741824")
    (tmp_path / "memory.current").write_text("268435456")
    (tmp_path / "memory.swap.max").write_text("0")

    result = snapshot(tmp_path, cpu_count=8)

    assert result["cgroup_version"] == 2
    assert result["controllers"] == ["cpu", "cpuset", "memory"]
    assert result["cpu"]["quota_cores"] == 2.0
    assert result["cpu"]["advisory_cpu_budget"] == 2
    assert result["memory"]["limit_bytes"] == 1073741824
    assert result["profiles"]["interactive"]["memory_limit_bytes"] == 268435456
    assert result["enforcement"] == "not_configured_read_only"
