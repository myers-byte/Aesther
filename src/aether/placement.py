"""Explainable, non-actuating CPU placement planner."""

from collections import defaultdict

WORKLOADS = {"latency", "throughput", "balanced", "background"}


def plan_placement(contract, topology=None, resources=None):
    """Build a placement proposal from observed capacity; never pin or launch."""
    if not isinstance(contract, dict):
        raise ValueError("placement contract must be an object")
    workload = contract.get("workload", "balanced")
    if not isinstance(workload, str) or workload not in WORKLOADS:
        raise ValueError("workload must be latency, throughput, balanced or background")
    vcpus = contract.get("vcpu_count", 1)
    if type(vcpus) is not int or not 1 <= vcpus <= 64:
        raise ValueError("vcpu_count must be an integer from 1 to 64")
    memory_mib = contract.get("memory_mib", 1024)
    if type(memory_mib) is not int or not 128 <= memory_mib <= 65536:
        raise ValueError("memory_mib must be an integer from 128 to 65536")
    use_smt = contract.get("use_smt", False)
    if type(use_smt) is not bool:
        raise ValueError("use_smt must be a boolean")

    if topology is None:
        from .topology import snapshot

        topology = snapshot()
    if resources is None:
        from .resources import snapshot

        resources = snapshot()

    allowed = set(topology.get("allowed_cpu_ids", []))
    cpu_rows = [row for row in topology.get("cpus", []) if row.get("id") in allowed]
    if not allowed or not cpu_rows:
        return {
            "feasible": False,
            "reason": "No process-allowed online CPUs are available in the topology evidence.",
            "selected_cpu_ids": [],
            "applied": False,
            "mode": "simulation_only",
        }

    memory_data = resources.get("memory") or {}
    memory_limit = memory_data.get("limit_bytes")
    memory_current = memory_data.get("current_bytes") or 0
    memory_reserve = 256 * 1024 * 1024
    memory_headroom = max(0, memory_limit - memory_current - memory_reserve) if memory_limit is not None else None
    requested_bytes = memory_mib * 1024 * 1024
    if memory_headroom is not None and requested_bytes > memory_headroom:
        return {
            "feasible": False,
            "reason": "Requested guest memory exceeds the observed cgroup memory limit.",
            "selected_cpu_ids": [],
            "requested_memory_bytes": requested_bytes,
            "memory_limit_bytes": memory_limit,
            "memory_current_bytes": memory_current,
            "memory_reserve_bytes": memory_reserve,
            "memory_headroom_bytes": memory_headroom,
            "applied": False,
            "mode": "simulation_only",
        }

    cores = defaultdict(list)
    core_topology_complete = True
    for row in cpu_rows:
        package = row.get("package_id")
        core = row.get("core_id")
        if package is not None and core is not None:
            key = ("core", package, core)
        elif row.get("thread_siblings_observed") and row.get("thread_siblings"):
            key = ("siblings", tuple(sorted(set(row["thread_siblings"]))))
        else:
            core_topology_complete = False
            key = ("logical", row["id"])
        cores[key].append(row)

    core_groups = []
    for key, members in cores.items():
        members.sort(key=lambda item: item["id"])
        capacities = [item.get("capacity") for item in members if isinstance(item.get("capacity"), int)]
        core_groups.append(
            {
                "key": key,
                "members": members,
                "capacity": max(capacities) if capacities else None,
            }
        )

    capacity_values = [group["capacity"] for group in core_groups if group["capacity"] is not None]
    heterogeneous = len(capacity_values) == len(core_groups) and len(set(capacity_values)) > 1
    if heterogeneous and workload in {"latency", "throughput"}:
        core_groups.sort(key=lambda group: (-(group["capacity"] or 0), group["members"][0]["id"]))
        policy = "higher_kernel_capacity_first"
    elif heterogeneous and workload == "background":
        core_groups.sort(
            key=lambda group: (group["capacity"] if group["capacity"] is not None else 0, group["members"][0]["id"])
        )
        policy = "lower_kernel_capacity_first"
    else:
        core_groups.sort(key=lambda group: group["members"][0]["id"])
        policy = "topology_spread_no_capacity_ranking"

    physical_candidates = [group["members"][0]["id"] for group in core_groups]
    if vcpus > 1 and not core_topology_complete and not use_smt:
        return {
            "feasible": False,
            "reason": "Physical-core and SMT relationships are not fully observable; refusing a multi-vCPU no-SMT placement guess.",
            "selected_cpu_ids": [],
            "physical_core_identity_available": False,
            "requested_vcpus": vcpus,
            "applied": False,
            "mode": "simulation_only",
        }
    if vcpus > len(physical_candidates) and not use_smt:
        return {
            "feasible": False,
            "reason": "Requested vCPU count exceeds allowed physical-core candidates; set use_smt=true to permit sibling threads.",
            "selected_cpu_ids": [],
            "physical_core_candidates": len(physical_candidates),
            "requested_vcpus": vcpus,
            "applied": False,
            "mode": "simulation_only",
        }

    selected = list(physical_candidates[:vcpus])
    if len(selected) < vcpus and use_smt:
        already = set(selected)
        for group in core_groups:
            for member in group["members"]:
                cpu_id = member["id"]
                if cpu_id not in already:
                    selected.append(cpu_id)
                    already.add(cpu_id)
                    if len(selected) == vcpus:
                        break
            if len(selected) == vcpus:
                break

    if len(selected) < vcpus:
        return {
            "feasible": False,
            "reason": "Insufficient allowed logical CPUs for the requested vCPU count.",
            "selected_cpu_ids": [],
            "applied": False,
            "mode": "simulation_only",
        }

    quota = (resources.get("cpu") or {}).get("quota_cores")
    warnings = []
    if quota is not None and quota < vcpus:
        warnings.append(
            "Configured vCPU count exceeds observed CPU-time quota; guest vCPUs may be throttled. This plan does not change quota."
        )
    if not heterogeneous:
        warnings.append(
            "Comparable kernel CPU-capacity values are unavailable; no performance/efficiency ranking was inferred."
        )
    if workload == "background" and heterogeneous:
        warnings.append(
            "Lower kernel capacity is a placement hint, not measured energy data; lower-power operation is not guaranteed."
        )
    if use_smt:
        warnings.append("SMT sibling placement is enabled by the requested contract.")

    return {
        "feasible": True,
        "workload": workload,
        "requested_vcpus": vcpus,
        "selected_cpu_ids": selected,
        "physical_core_candidates": len(physical_candidates),
        "physical_core_identity_available": core_topology_complete,
        "use_smt": use_smt,
        "placement_policy": policy,
        "requested_memory_mib": memory_mib,
        "observed_cpu_quota_cores": quota,
        "warnings": warnings,
        "explanation": "Placement is a proposal only. QEMU vCPU pinning, cgroup changes and host scheduler changes are not performed.",
        "applied": False,
        "mode": "simulation_only",
    }
