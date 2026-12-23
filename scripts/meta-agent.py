#!/usr/bin/env python3
"""Evidence-first meta-agent loop. It observes and simulates; it never mutates the host."""

from __future__ import annotations

import argparse
import json
import os
import platform
import time
from pathlib import Path


def _read_int(path: str) -> int | None:
    try:
        return int(Path(path).read_text().strip())
    except (OSError, ValueError):
        return None


def observe() -> dict:
    mem_total = mem_available = None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            if key == "MemTotal":
                mem_total = int(value.split()[0]) * 1024
            elif key == "MemAvailable":
                mem_available = int(value.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    try:
        load1 = os.getloadavg()[0]
    except (OSError, AttributeError):
        load1 = None
    cpus = os.cpu_count() or 1
    used_ratio = None
    if mem_total and mem_available is not None and mem_total > 0:
        used_ratio = max(0.0, min(1.0, 1 - mem_available / mem_total))
    return {
        "timestamp": time.time(),
        "platform": platform.platform(),
        "cpu_count": cpus,
        "load1": load1,
        "memory_total_bytes": mem_total,
        "memory_used_ratio": used_ratio,
        "kvm_accessible": os.access("/dev/kvm", os.R_OK | os.W_OK),
        "ebpf_tracefs": Path("/sys/kernel/tracing").is_dir(),
    }


def analyse(snapshot: dict, policy: dict) -> dict:
    threshold = float(policy.get("memory_pressure_threshold", 0.90))
    ratio = snapshot.get("memory_used_ratio")
    if ratio is not None and ratio >= threshold:
        return {
            "action": "recommend_reduce_batch_concurrency",
            "reason": f"memory pressure {ratio:.3f} >= {threshold:.3f}",
            "risk": "low",
            "requires_human_approval": True,
        }
    return {"action": "none", "reason": "no policy threshold crossed", "risk": "none", "requires_human_approval": False}


def simulate(snapshot: dict, proposal: dict, policy: dict) -> dict:
    # Deterministic resource model for policy screening, not a hardware twin.
    action = proposal.get("action")
    baseline = snapshot.get("memory_used_ratio")
    relief = float(policy.get("simulated_memory_relief", 0.03))
    projected = None
    if action == "recommend_reduce_batch_concurrency" and baseline is not None:
        projected = max(0.0, baseline - max(0.0, min(relief, 0.10)))
    allowed = action in set(policy.get("allowed_actions", []))
    improves = projected is not None and projected < baseline
    return {
        "accepted": bool(allowed and improves),
        "model": "deterministic-memory-pressure-v1",
        "baseline_memory_used_ratio": baseline,
        "projected_memory_used_ratio": projected,
        "policy_allowlisted": bool(allowed),
        "improves": bool(improves),
        "note": "Heuristic simulation only; no host state is changed.",
    }


def cycle(policy: dict) -> dict:
    snapshot = observe()
    proposal = analyse(snapshot, policy)
    twin = simulate(snapshot, proposal, policy)
    canary = {
        "passed": proposal["action"] == "none" or (proposal["requires_human_approval"] and twin["accepted"]),
        "note": "Canary is a policy gate only; no workload was modified.",
    }
    return {
        "observed": snapshot,
        "proposal": proposal,
        "digital_twin": twin,
        "canary": canary,
        "decision": (
            "observe_only"
            if proposal["action"] != "none" and not canary["passed"]
            else ("approval_required" if proposal["action"] != "none" else "no_change")
        ),
        "actuation": "disabled",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=int(os.getenv("AETHER_META_INTERVAL", "10")))
    parser.add_argument("--output", default=os.getenv("AETHER_META_LOG", "build/meta-agent.jsonl"))
    args = parser.parse_args()
    if not 1 <= args.interval <= 3600:
        parser.error("--interval must be between 1 and 3600 seconds")
    policy_path = Path(os.getenv("AETHER_META_POLICY", "meta/policy/default.json"))
    policy = json.loads(policy_path.read_text()) if policy_path.exists() else {}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    while True:
        result = cycle(policy)
        with output.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(result, sort_keys=True) + "\n")
        print(json.dumps(result, sort_keys=True), flush=True)
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
