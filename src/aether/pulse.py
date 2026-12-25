"""One reading a second for this computer and each running guest, kept for ten minutes."""

import collections
import os
import threading
import time
from pathlib import Path

KEEP = 600
TICKS, PAGE = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")


class Pulse:
    def __init__(self, fleet, clock=time.time, proc="/proc"):
        self.fleet, self.clock, self.proc = fleet, clock, Path(proc)
        self.host = collections.deque(maxlen=KEEP)
        self.guests, self._last, self._running = {}, {}, {}
        self._stop, self._thread, self._lock = threading.Event(), None, threading.Lock()

    def refresh(self, running):
        self._running = {vm_id: state["pid"] for vm_id, state in running.items() if state.get("pid")}

    def _rate(self, key, value, now):
        before = self._last.get(key)
        self._last[key] = (value, now)
        if before is None or now <= before[1] or value < before[0]:
            return 0.0
        return (value - before[0]) / (now - before[1])

    def _host(self, now):
        """Android hides some of these from apps; what cannot be read is left out."""
        item = {"at": round(now, 1)}
        try:
            fields = list(map(int, (self.proc / "stat").read_text().split("\n", 1)[0].split()[1:9]))
            idle = self._rate("idle", fields[3] + fields[4], now) / TICKS
            item["cpu"] = round(max(0.0, 100 * (1 - idle / os.cpu_count())), 1) if len(self.host) else 0.0
        except PermissionError:  # Android tells an app about its own work only
            item["cpu"] = round(100 * self._rate("own", self._own(), now) / TICKS / os.cpu_count(), 1)
            item["cpu_is_own"] = True
        except (OSError, ValueError, IndexError):
            pass
        try:
            memory = dict(line.split(":") for line in (self.proc / "meminfo").read_text().splitlines())
            total, free = (int(memory[name].split()[0]) >> 10 for name in ("MemTotal", "MemAvailable"))
            item.update(memory_mib=total - free, memory_total_mib=total)
        except (OSError, ValueError, KeyError):
            pass
        try:
            received = sent = 0
            for line in (self.proc / "net/dev").read_text().splitlines()[2:]:
                name, _, values = line.partition(":")
                if name.strip() != "lo":
                    received, sent = received + int(values.split()[0]), sent + int(values.split()[8])
            item.update(
                received_bps=round(self._rate("rx", received, now)), sent_bps=round(self._rate("tx", sent, now))
            )
        except (OSError, ValueError, IndexError):
            pass
        return item

    def _own(self):
        """Processor time of every process we may look at: AETHER and its machines."""
        total = 0
        for path in self.proc.glob("[0-9]*/stat"):
            try:
                fields = path.read_text().rsplit(")", 1)[1].split()
                total += int(fields[11]) + int(fields[12])
            except (OSError, ValueError, IndexError):
                pass
        return total

    def _guest(self, vm_id, pid, now):
        base = self.proc / str(pid)
        fields = (base / "stat").read_text().rsplit(")", 1)[1].split()
        item = {
            "at": round(now, 1),
            "cpu": round(100 * self._rate((pid, "cpu"), int(fields[11]) + int(fields[12]), now) / TICKS, 1),
            "memory_mib": int(fields[21]) * PAGE >> 20,
        }
        try:
            disk = dict(line.split(": ") for line in (base / "io").read_text().splitlines())
            item["read_bps"] = round(self._rate((pid, "read"), int(disk["read_bytes"]), now))
            item["write_bps"] = round(self._rate((pid, "write"), int(disk["write_bytes"]), now))
        except (OSError, ValueError, KeyError):
            pass
        return item

    def tick(self):
        now, running = self.clock(), dict(self._running)
        with self._lock:
            self.host.append(self._host(now))
            for vm_id, pid in running.items():
                try:
                    self.guests.setdefault(vm_id, collections.deque(maxlen=KEEP)).append(self._guest(vm_id, pid, now))
                except (OSError, ValueError, IndexError):
                    pass  # it stopped meanwhile
            for vm_id in set(self.guests) - set(running):
                if self.guests[vm_id] and now - self.guests[vm_id][-1]["at"] > KEEP:
                    del self.guests[vm_id]
            alive = {str(pid) for pid in running.values()}
            self._last = {k: v for k, v in self._last.items() if not isinstance(k, tuple) or str(k[0]) in alive}

    def overview(self, seconds=120):
        with self._lock:
            return {
                "host": list(self.host)[-seconds:],
                "guests": {vm_id: list(items)[-seconds:] for vm_id, items in self.guests.items()},
            }

    def start(self):
        def loop():
            while not self._stop.wait(1):
                self.tick()

        self._thread = threading.Thread(target=loop, daemon=True, name="pulse")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(3)
