"""Always-on STOCHASTICA runtime supervisor.

This process starts with the AETHER control plane, before any browser UI is opened.
It measures the host process clock and scheduler; it does not claim physical sensor
entropy, a hardware TRNG, or guaranteed real-time scheduling.
"""
from collections import deque
import os
from pathlib import Path
import threading
import time


class StochasticaRuntime:
    def __init__(self, period_seconds=0.1, history_size=512):
        self.period = max(0.02, float(period_seconds))
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._started_ns = 0
        self._last_mono_ns = 0
        self._last_wall_ns = 0
        self._ticks = 0
        self._intervals_ms = deque(maxlen=history_size)
        self._deadline_errors_ms = deque(maxlen=history_size)
        self._wall_offsets_ms = deque(maxlen=history_size)

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.snapshot()
            self._stop.clear()
            self._started_ns = time.monotonic_ns()
            self._last_mono_ns = 0
            self._last_wall_ns = 0
            self._ticks = 0
            self._thread = threading.Thread(target=self._run, name="stochastica-keep-alive", daemon=True)
            self._thread.start()
        return self.snapshot()

    def _run(self):
        period_ns = int(self.period * 1_000_000_000)
        deadline = time.monotonic_ns()
        while not self._stop.is_set():
            now_mono = time.monotonic_ns()
            now_wall = time.time_ns()
            with self._lock:
                if self._last_mono_ns:
                    interval_ms = (now_mono - self._last_mono_ns) / 1_000_000
                    self._intervals_ms.append(interval_ms)
                    self._deadline_errors_ms.append((now_mono - deadline) / 1_000_000)
                self._wall_offsets_ms.append((now_wall - now_mono) / 1_000_000)
                self._last_mono_ns = now_mono
                self._last_wall_ns = now_wall
                self._ticks += 1
            deadline += period_ns
            remaining = deadline - time.monotonic_ns()
            if remaining <= -period_ns * 4:
                deadline = time.monotonic_ns()
                remaining = 0
            self._stop.wait(max(0, remaining) / 1_000_000_000)

    @staticmethod
    def _mean(values):
        return sum(values) / len(values) if values else None

    @staticmethod
    def _percentile(values, q):
        if not values:
            return None
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, max(0, int((len(ordered) - 1) * q)))]


    def keep_alive(self):
        """Return whether the supervisor heartbeat thread is currently alive."""
        thread = self._thread
        return bool(thread and thread.is_alive() and not self._stop.is_set())

    @staticmethod
    def _read_host_sensors():
        """Read only host-exposed sysfs telemetry; unavailable sensors stay absent."""
        root = Path("/sys")
        result = {"thermal_c": [], "cpu_frequency_mhz": [], "battery_voltage_v": [],
                  "battery_current_a": [], "battery_capacity_pct": []}
        for path in (root / "class/thermal").glob("thermal_zone*/temp"):
            try:
                value = float(path.read_text().strip())
                result["thermal_c"].append(round(value / 1000 if abs(value) > 1000 else value, 2))
            except (OSError, ValueError):
                continue
        for path in (root / "devices/system/cpu").glob("cpu*/cpufreq/scaling_cur_freq"):
            try:
                result["cpu_frequency_mhz"].append(round(float(path.read_text().strip()) / 1000, 2))
            except (OSError, ValueError):
                continue
        for supply in (root / "class/power_supply").glob("*"):
            if not supply.is_dir():
                continue
            for filename, key, divisor in (("voltage_now", "battery_voltage_v", 1_000_000),
                                           ("current_now", "battery_current_a", 1_000_000),
                                           ("capacity", "battery_capacity_pct", 1)):
                try:
                    value = float((supply / filename).read_text().strip()) / divisor
                    result[key].append(round(value, 4 if divisor == 1_000_000 else 2))
                except (OSError, ValueError):
                    continue
        result["availability"] = {key: ("LIVE" if values else "UNAVAILABLE") for key, values in result.items() if isinstance(values, list)}
        return result

    def snapshot(self):
        with self._lock:
            thread = self._thread
            now = time.monotonic_ns()
            intervals = list(self._intervals_ms)
            errors = list(self._deadline_errors_ms)
            offsets = list(self._wall_offsets_ms)
            started = self._started_ns
            return {
                "service": "stochastica-runtime",
                "state": "LIVE" if thread and thread.is_alive() and not self._stop.is_set() else "STOPPED",
                "keep_alive": self.keep_alive(),
                "uptime_seconds": max(0.0, (now - started) / 1_000_000_000) if started else 0.0,
                "heartbeat_age_ms": max(0.0, (now - self._last_mono_ns) / 1_000_000) if self._last_mono_ns else None,
                "ticks": self._ticks,
                "period_ms": self.period * 1000,
                "interval_mean_ms": self._mean(intervals),
                "interval_p99_ms": self._percentile(intervals, 0.99),
                "scheduler_error_mean_ms": self._mean(errors),
                "wall_monotonic_offset_ms": offsets[-1] if offsets else None,
                "clock_source": "host time.monotonic_ns + time.time_ns",
                "physical_entropy_credit_bits": 0,
                "sensor_sources": "host sysfs telemetry is read-only when exposed; browser permissions remain user-controlled",
                "host_sensors": self._read_host_sensors(),
            }

    def stop(self, timeout=2.0):
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=max(0.0, timeout))
        return not (thread and thread.is_alive())
