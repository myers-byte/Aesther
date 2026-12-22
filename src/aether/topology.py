"""Read-only Linux CPU topology and heterogeneous-capacity discovery.

This module describes what the kernel exports. It never changes affinity,
frequency governors, IRQ routing, cgroups, or scheduler policy.
"""

import os
import re
from pathlib import Path

from .resources import parse_cpu_set


def _read(path):
    try:
        return Path(path).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None


def _integer(path):
    value = _read(path)
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _cache_bytes(value):
    if not value:
        return None
    match = re.fullmatch(r"(\d+)([KMG]?)", value.strip(), re.IGNORECASE)
    if not match:
        return None
    scale = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3}
    return int(match.group(1)) * scale[match.group(2).upper()]


def _cpu_ids(cpu_root):
    online = _read(cpu_root / "online")
    if online:
        try:
            return parse_cpu_set(online)
        except ValueError:
            pass
    found = []
    for item in cpu_root.glob("cpu[0-9]*"):
        match = re.fullmatch(r"cpu(\d+)", item.name)
        if match and item.is_dir():
            found.append(int(match.group(1)))
    return sorted(found)


def snapshot(sys_root="/sys/devices/system", affinity=None):
    """Return topology, cache, NUMA and capacity hints without host mutation."""
    sys_root = Path(sys_root)
    cpu_root = sys_root / "cpu"
    online = _cpu_ids(cpu_root)

    if affinity is None:
        try:
            affinity = sorted(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            affinity = None
    allowed = set(online)
    if affinity is not None:
        allowed.intersection_update(int(cpu) for cpu in affinity)

    cpus = []
    core_keys = set()
    core_type_values = set()
    for cpu_id in online:
        base = cpu_root / f"cpu{cpu_id}"
        topo = base / "topology"
        siblings_raw = _read(topo / "thread_siblings_list")
        try:
            siblings = parse_cpu_set(siblings_raw) if siblings_raw else [cpu_id]
        except ValueError:
            siblings = [cpu_id]
        package = _integer(topo / "physical_package_id")
        core = _integer(topo / "core_id")
        if package is not None and core is not None:
            core_keys.add((package, core))
        core_type = _integer(topo / "core_type")
        if core_type is not None:
            core_type_values.add(core_type)
        capacity = _integer(base / "cpu_capacity")
        frequency = _integer(base / "cpufreq" / "cpuinfo_max_freq")
        if frequency is None:
            frequency = _integer(base / "cpufreq" / "scaling_max_freq")
        cpus.append(
            {
                "id": cpu_id,
                "online": True,
                "allowed_to_process": cpu_id in allowed,
                "package_id": package,
                "core_id": core,
                "thread_siblings": siblings,
                "thread_siblings_observed": bool(siblings_raw),
                "capacity": capacity,
                "max_frequency_khz": frequency,
                "core_type": core_type,
            }
        )

    capacity_groups = {}
    for cpu in cpus:
        if cpu["capacity"] is not None:
            capacity_groups.setdefault(cpu["capacity"], []).append(cpu["id"])
    sorted_capacities = sorted(capacity_groups)
    clusters = []
    for capacity in sorted_capacities:
        if len(sorted_capacities) == 1:
            kind = "uniform_or_unknown"
        elif capacity == sorted_capacities[-1]:
            kind = "higher_capacity"
        elif capacity == sorted_capacities[0]:
            kind = "lower_capacity"
        else:
            kind = "intermediate_capacity"
        clusters.append(
            {
                "capacity": capacity,
                "kind": kind,
                "cpu_ids": capacity_groups[capacity],
                "online_count": len(capacity_groups[capacity]),
                "allowed_count": sum(cpu_id in allowed for cpu_id in capacity_groups[capacity]),
            }
        )

    core_type_groups = {}
    for cpu in cpus:
        if cpu["core_type"] is not None:
            core_type_groups.setdefault(cpu["core_type"], []).append(cpu["id"])

    cache_entries = {}
    for cpu in cpus:
        cache_root = cpu_root / f"cpu{cpu['id']}" / "cache"
        for index in sorted(cache_root.glob("index*")):
            level = _integer(index / "level")
            cache_type = _read(index / "type")
            shared_raw = _read(index / "shared_cpu_list")
            try:
                shared = parse_cpu_set(shared_raw) if shared_raw else []
            except ValueError:
                shared = []
            key = (level, cache_type, tuple(shared))
            cache_entries[key] = {
                "level": level,
                "type": cache_type,
                "size_bytes": _cache_bytes(_read(index / "size")),
                "shared_cpu_ids": shared,
            }

    numa_nodes = []
    node_root = sys_root / "node"
    for node in sorted(node_root.glob("node[0-9]*")):
        match = re.fullmatch(r"node(\d+)", node.name)
        if not match:
            continue
        cpulist = _read(node / "cpulist")
        try:
            node_cpus = parse_cpu_set(cpulist) if cpulist else []
        except ValueError:
            node_cpus = []
        numa_nodes.append({"id": int(match.group(1)), "cpu_ids": node_cpus})

    return {
        "source": "linux-sysfs-read-only",
        "architecture": os.uname().machine if hasattr(os, "uname") else "unknown",
        "online_cpu_ids": online,
        "allowed_cpu_ids": sorted(allowed),
        "online_logical_cpus": len(online),
        "allowed_logical_cpus": len(allowed),
        "physical_cores_observed": len(core_keys) if core_keys else None,
        "heterogeneous_capacity_available": len(sorted_capacities) > 1,
        "core_type_clusters": [{"core_type": kind, "cpu_ids": ids} for kind, ids in sorted(core_type_groups.items())],
        "heterogeneous_core_type_available": len(core_type_values) > 1,
        "capacity_clusters": clusters,
        "cpus": cpus,
        "caches": sorted(cache_entries.values(), key=lambda item: (item["level"] or 0, item["type"] or "")),
        "numa_nodes": numa_nodes,
        "scheduling_guidance": {
            "latency_sensitive_cpu_ids": [
                cpu_id for cpu_id in capacity_groups[sorted_capacities[-1]] if cpu_id in allowed
            ]
            if sorted_capacities
            else sorted(allowed),
            "background_cpu_ids": [cpu_id for cpu_id in capacity_groups[sorted_capacities[0]] if cpu_id in allowed]
            if len(sorted_capacities) > 1
            else sorted(allowed),
            "mode": "advisory_only",
            "applied": False,
            "reason": (
                "Kernel CPU capacity values provide an advisory ordering."
                if sorted_capacities
                else "No comparable CPU capacity values are exposed; core-type identifiers are reported without assuming their vendor-specific meaning."
            )
            + " No process affinity or scheduler policy is changed.",
        },
    }
