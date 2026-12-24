"""Give each guest the memory it is using plus some room, and give the rest back to the others."""

import time

from .vm import VMError

ROOM, CALM_S = 1.35, 15
BALLOON = "/machine/peripheral/balloon0"


def wanted(total_mib, available_mib, low, high):
    """``total`` is what the guest has now. A quarter of what it uses, or 256 MiB, stays free."""
    used = max(0, total_mib - available_mib)
    return max(low, min(high, int(max(used * ROOM, used + 256)) // 16 * 16))


class Autosize:
    def __init__(self, fleet, clock=time.monotonic):
        self.fleet, self.clock = fleet, clock
        self._asked, self.seen = {}, {}

    def refresh(self, running):
        for vm_id in set(self._asked) - set(running):
            self._asked.pop(vm_id), self.seen.pop(vm_id, None)
        for vm_id, state in running.items():
            low = state.get("features", {}).get("autosize_from_mib")
            if low and self.clock() - self._asked.get(vm_id, -CALM_S) >= CALM_S:
                self._asked[vm_id] = self.clock()
                try:
                    self._size(vm_id, self.fleet.get(vm_id), low, state["memory_mib"])
                except (VMError, KeyError, TypeError, OSError):
                    pass  # paused, stopping, or its system has no balloon driver yet

    def _size(self, vm_id, manager, low, high):
        stats = manager._qmp("qom-get", {"path": BALLOON, "property": "guest-stats"})
        if not stats.get("last-update"):
            path = {"path": BALLOON, "property": "guest-stats-polling-interval", "value": 5}
            manager._qmp("qom-set", path)
            return
        now = manager._qmp("query-balloon")["actual"] >> 20
        free, total = (stats["stats"][name] >> 20 for name in ("stat-available-memory", "stat-total-memory"))
        if not 0 < free <= total <= now * 2:
            return  # this guest does not report it
        target = wanted(now, free, low, high)
        self.seen[vm_id] = {"memory_mib": now, "used_mib": now - free, "wanted_mib": target}
        if abs(target - now) >= max(64, now // 10):
            manager._qmp("balloon", {"value": target << 20})
