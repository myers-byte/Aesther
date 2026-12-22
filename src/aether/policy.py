"""Deterministic capability policy; this module never executes commands."""

READ_ONLY_TASKS = {"host_snapshot", "vm_preflight", "capacity_estimate", "gaming_preflight", "meta_observe"}
VM_ACTIONS = {"vm_start", "vm_stop", "vm_pause", "vm_resume", "vm_disk_create", "vm_snapshot"}


def evaluate(action, params=None):
    params = params or {}
    if action in READ_ONLY_TASKS:
        return {"allowed": True, "risk": "low", "requires_approval": False, "reason": "Fixed read-only task"}
    if action in VM_ACTIONS:
        return {
            "allowed": True,
            "risk": "high",
            "requires_approval": True,
            "reason": "Host or guest state mutation requires an explicit local operator action",
        }
    return {
        "allowed": False,
        "risk": "blocked",
        "requires_approval": True,
        "reason": "Action is not in the capability allowlist",
    }
