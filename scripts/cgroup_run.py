#!/usr/bin/env python3
"""Run a child in a new bounded cgroup-v2 leaf without changing parent limits."""

import argparse
import os
import sys
import time
from pathlib import Path

PROFILES = {
    "interactive": {"cpu.max": "50000 100000", "memory.max": 536870912, "pids.max": 64},
    "balanced": {"cpu.max": "200000 100000", "memory.max": 2147483648, "pids.max": 128},
    "batch": {"cpu.max": "400000 100000", "memory.max": 4294967296, "pids.max": 256},
    "realtime-observe": {"cpu.max": "max 100000", "memory.max": 1073741824, "pids.max": 64},
}


def validate_profile(name):
    if name not in PROFILES:
        raise ValueError(f"unknown profile: {name}")
    return dict(PROFILES[name])


def run(profile, command, root=None):
    limits = validate_profile(profile)
    root = Path(root or os.environ.get("AETHER_CGROUP_ROOT", "/sys/fs/cgroup"))
    controllers = (root / "cgroup.controllers").read_text().split()
    if not {"cpu", "memory", "pids"}.issubset(controllers):
        raise RuntimeError("cpu, memory and pids controllers unavailable")
    leaf = root / f"aether-{os.getpid()}-{int(time.time())}"
    leaf.mkdir(mode=0o755)
    try:
        for name, value in limits.items():
            (leaf / name).write_text(str(value))
        pid = os.fork()
        if pid == 0:
            try:
                (leaf / "cgroup.procs").write_text(str(os.getpid()))
                os.execvp(command[0], command)
            except BaseException as exc:
                print(f"cgroup child failed: {exc}", file=sys.stderr)
                os._exit(127)
        _, status = os.waitpid(pid, 0)
        return os.waitstatus_to_exitcode(status)
    finally:
        procs = leaf / "cgroup.procs"
        if procs.exists() and procs.read_text().strip():
            raise RuntimeError(f"cgroup still populated: {leaf}")
        leaf.rmdir()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profile", choices=sorted(PROFILES), required=True)
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args()
    cmd = a.command[1:] if a.command and a.command[0] == "--" else a.command
    if not cmd:
        p.error("command required after --")
    if os.geteuid() != 0:
        p.error("requires root or delegated cgroup-v2 access")
    try:
        return run(a.profile, cmd)
    except (OSError, RuntimeError, ValueError) as e:
        print(f"cgroup-run: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
