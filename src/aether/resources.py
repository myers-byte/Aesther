"""Read-only cgroup v2 inspection and advisory worker resource profiles.

This module never writes cgroup files or changes host scheduling. It reports
what the current process can observe and calculates operator-reviewable plans.
"""
import os
from pathlib import Path


def parse_cpu_set(value):
    """Parse Linux cpulist syntax (for example '0-3,6') into sorted CPU IDs."""
    cpus = set()
    for part in (value or "").strip().split(","):
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            lo, hi = int(start), int(end)
            if lo < 0 or hi < lo or hi - lo > 65535:
                raise ValueError("invalid CPU range")
            cpus.update(range(lo, hi + 1))
        else:
            cpu = int(part)
            if cpu < 0:
                raise ValueError("invalid CPU index")
            cpus.add(cpu)
    return sorted(cpus)


def _read(path):
    try:
        return Path(path).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None


def _limit(value):
    if value is None or value == "max":
        return None
    try:
        parsed = int(value)
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError):
        return None


def snapshot(root="/sys/fs/cgroup", cpu_count=None):
    """Return cgroup limits and safe advisory profiles without mutating the host."""
    root = Path(root)
    host_cpus = max(1, int(cpu_count or os.cpu_count() or 1))
    controllers = (_read(root / "cgroup.controllers") or "").split()
    cpuset_raw = _read(root / "cpuset.cpus.effective")
    try:
        cpuset = parse_cpu_set(cpuset_raw) if cpuset_raw else []
    except ValueError:
        cpuset = []
    quota_raw = _read(root / "cpu.max")
    quota_cores = None
    quota_period_us = None
    if quota_raw:
        fields = quota_raw.split()
        if len(fields) == 2:
            quota_period_us = _limit(fields[1])
            quota = _limit(fields[0])
            if quota is not None and quota_period_us:
                quota_cores = round(quota / quota_period_us, 3)
    memory_limit = _limit(_read(root / "memory.max"))
    memory_current = _limit(_read(root / "memory.current"))
    swap_limit = _limit(_read(root / "memory.swap.max"))
    effective_cpus = len(cpuset) if cpuset else host_cpus
    if quota_cores is not None:
        effective_cpus = max(1, min(effective_cpus, int(quota_cores) if quota_cores >= 1 else 1))
    cpu_budget = max(1, effective_cpus)
    memory_budget = memory_limit
    profiles = {
        "interactive": {
            "cpu_workers": 1,
            "memory_fraction": 0.25,
            "intent": "Keep foreground responsiveness; reserve most host capacity.",
        },
        "balanced": {
            "cpu_workers": max(1, cpu_budget // 2),
            "memory_fraction": 0.50,
            "intent": "Share capacity between interactive work and background jobs.",
        },
        "batch": {
            "cpu_workers": max(1, cpu_budget - 1),
            "memory_fraction": 0.70,
            "intent": "Use spare CPU and memory while retaining a host reserve.",
        },
        "realtime": {
            "cpu_workers": 1,
            "memory_fraction": 0.20,
            "intent": "Conservative reservation proposal only; not a real-time guarantee.",
        },
    }
    for profile in profiles.values():
        profile["memory_limit_bytes"] = (
            int(memory_budget * profile["memory_fraction"])
            if memory_budget is not None else None
        )
    return {
        "cgroup_version": 2 if (root / "cgroup.controllers").exists() else None,
        "controllers": controllers,
        "delegated_write_access": os.access(root, os.W_OK),
        "enforcement": "not_configured_read_only",
        "cpu": {
            "host_logical_cpus": host_cpus,
            "effective_cpu_set": cpuset,
            "quota_cores": quota_cores,
            "quota_period_us": quota_period_us,
            "advisory_cpu_budget": cpu_budget,
        },
        "memory": {
            "limit_bytes": memory_limit,
            "current_bytes": memory_current,
            "swap_limit_bytes": swap_limit,
        },
        "profiles": profiles,
        "safety": (
            "Profiles are advisory. No cgroup, affinity, IRQ, governor, or kernel "
            "settings are changed by this endpoint."
        ),
    }
