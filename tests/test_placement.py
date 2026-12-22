from aether.placement import plan_placement


def _topology():
    return {
        "allowed_cpu_ids": [0, 2],
        "cpus": [
            {
                "id": 0,
                "package_id": 0,
                "core_id": 0,
                "thread_siblings": [0, 1],
                "thread_siblings_observed": True,
                "capacity": 1024,
            },
            {
                "id": 1,
                "package_id": 0,
                "core_id": 0,
                "thread_siblings": [0, 1],
                "thread_siblings_observed": True,
                "capacity": 1024,
            },
            {
                "id": 2,
                "package_id": 0,
                "core_id": 1,
                "thread_siblings": [2, 3],
                "thread_siblings_observed": True,
                "capacity": 512,
            },
            {
                "id": 3,
                "package_id": 0,
                "core_id": 1,
                "thread_siblings": [2, 3],
                "thread_siblings_observed": True,
                "capacity": 512,
            },
        ],
    }


def _resources():
    return {"cpu": {"quota_cores": 2.0}, "memory": {"limit_bytes": 8 * 1024**3}}


def test_latency_and_energy_workloads_choose_observed_capacity_clusters():
    latency = plan_placement({"workload": "latency", "vcpu_count": 1}, _topology(), _resources())
    background = plan_placement({"workload": "background", "vcpu_count": 1}, _topology(), _resources())
    assert latency["selected_cpu_ids"] == [0]
    assert latency["placement_policy"] == "higher_kernel_capacity_first"
    assert background["selected_cpu_ids"] == [2]
    assert background["placement_policy"] == "lower_kernel_capacity_first"
    assert any("not measured energy data" in warning for warning in background["warnings"])
    assert latency["applied"] is False and background["applied"] is False


def test_placement_respects_allowed_cpu_set_and_smt_contract():
    result = plan_placement({"workload": "balanced", "vcpu_count": 2}, _topology(), _resources())
    assert result["selected_cpu_ids"] == [0, 2]
    assert result["feasible"] is True
    rejected = plan_placement({"workload": "balanced", "vcpu_count": 3}, _topology(), _resources())
    assert rejected["feasible"] is False
    assert rejected["selected_cpu_ids"] == []


def test_placement_allows_smt_only_when_contract_requests_it():
    topology = _topology()
    topology["allowed_cpu_ids"] = [0, 1, 2, 3]
    result = plan_placement({"workload": "balanced", "vcpu_count": 3, "use_smt": True}, topology, _resources())
    assert result["feasible"] is True
    assert result["selected_cpu_ids"] == [0, 2, 1]
    assert any("SMT sibling" in warning for warning in result["warnings"])


def test_placement_fails_closed_on_memory_and_invalid_contracts():
    limited = {"cpu": {"quota_cores": 1.0}, "memory": {"limit_bytes": 512 * 1024**2}}
    result = plan_placement({"vcpu_count": 1, "memory_mib": 1024}, _topology(), limited)
    assert result["feasible"] is False
    assert "memory limit" in result["reason"]
    import pytest

    with pytest.raises(ValueError):
        plan_placement({"workload": "magic", "vcpu_count": 1}, _topology(), _resources())
    with pytest.raises(ValueError):
        plan_placement({"workload": "balanced", "vcpu_count": True}, _topology(), _resources())


def test_placement_does_not_guess_core_type_performance_order():
    topology = {
        "allowed_cpu_ids": [0, 1],
        "cpus": [
            {"id": 0, "package_id": 0, "core_id": 0, "capacity": None, "core_type": 1},
            {"id": 1, "package_id": 0, "core_id": 1, "capacity": None, "core_type": 2},
        ],
    }
    result = plan_placement({"workload": "latency", "vcpu_count": 2}, topology, _resources())
    assert result["selected_cpu_ids"] == [0, 1]
    assert result["placement_policy"] == "topology_spread_no_capacity_ranking"
    assert any("no performance/efficiency ranking" in warning for warning in result["warnings"])


def test_placement_does_not_rank_partial_capacity_evidence():
    topology = {
        "allowed_cpu_ids": [0, 1],
        "cpus": [
            {"id": 0, "package_id": 0, "core_id": 0, "capacity": 1024},
            {"id": 1, "package_id": 0, "core_id": 1, "capacity": None},
        ],
    }
    result = plan_placement({"workload": "latency", "vcpu_count": 2}, topology, _resources())
    assert result["placement_policy"] == "topology_spread_no_capacity_ranking"
    assert result["selected_cpu_ids"] == [0, 1]
    assert any("no performance/efficiency ranking" in warning for warning in result["warnings"])


def test_smt_never_selects_a_sibling_outside_process_allowed_set():
    result = plan_placement({"workload": "balanced", "vcpu_count": 3, "use_smt": True}, _topology(), _resources())
    assert result["feasible"] is False
    assert result["selected_cpu_ids"] == []


def test_sibling_topology_can_protect_smt_when_core_ids_are_unavailable():
    topology = {
        "allowed_cpu_ids": [0, 1, 2, 3],
        "cpus": [
            {"id": 0, "thread_siblings": [0, 1], "thread_siblings_observed": True, "capacity": 1024},
            {"id": 1, "thread_siblings": [0, 1], "thread_siblings_observed": True, "capacity": 1024},
            {"id": 2, "thread_siblings": [2, 3], "thread_siblings_observed": True, "capacity": 512},
            {"id": 3, "thread_siblings": [2, 3], "thread_siblings_observed": True, "capacity": 512},
        ],
    }
    result = plan_placement({"workload": "balanced", "vcpu_count": 2}, topology, _resources())
    assert result["feasible"] is True
    assert result["selected_cpu_ids"] == [0, 2]
    assert result["physical_core_identity_available"] is True


def test_unknown_smt_topology_blocks_multi_vcpu_without_explicit_smt():
    topology = {
        "allowed_cpu_ids": [0, 1],
        "cpus": [
            {"id": 0, "capacity": None},
            {"id": 1, "capacity": None},
        ],
    }
    result = plan_placement({"workload": "balanced", "vcpu_count": 2}, topology, _resources())
    assert result["feasible"] is False
    assert "SMT relationships are not fully observable" in result["reason"]
