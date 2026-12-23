"""CPU slices for guests: a hard share of host CPU time and fixed host CPUs."""

import os
from pathlib import Path

CGROUPS = Path("/sys/fs/cgroup")
PERIOD_US = 100_000


class SliceError(ValueError):
    pass


def service_group(own=None):
    """The delegated cgroup of the installed service, or ``None``. Its own processes live in ``supervisor``."""
    try:
        line = Path(own or "/proc/self/cgroup").read_text().strip().splitlines()[-1]
    except OSError:
        return None
    if not line.startswith("0::") or not line.endswith("/supervisor"):
        return None
    group = CGROUPS / line[4:].removesuffix("/supervisor")
    return group if os.access(group / "cgroup.subtree_control", os.W_OK) else None


def require():
    group = service_group()
    if group is None:
        raise SliceError("CPU limits need the installed Linux service, which owns a control group")
    if "cpu" not in (group / "cgroup.controllers").read_text().split():
        raise SliceError("this host does not let the service control CPU time")
    return group


def limit(name, pid, percent):
    """Move a guest into its own group and cap it. 0 removes the cap."""
    group = require()
    (group / "cgroup.subtree_control").write_text("+cpu")
    guest = group / f"guest-{name}"
    guest.mkdir(exist_ok=True)
    (guest / "cpu.max").write_text(f"{percent * PERIOD_US // 100 if percent else 'max'} {PERIOD_US}")
    (guest / "cgroup.procs").write_text(str(pid))
    return (guest / "cpu.max").read_text().strip()


def pin(threads, cpus):
    """Give each virtual CPU thread its own host CPU, repeating the list when it is shorter."""
    return {
        thread: (os.sched_setaffinity(thread, {cpus[index % len(cpus)]}), sorted(os.sched_getaffinity(thread)))[1]
        for index, thread in enumerate(threads)
    }
