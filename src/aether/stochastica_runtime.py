"""STOCHASTICA runtime: real host telemetry, deterministic reservoir input and measured-energy ledger.

Browser sensor observations are computational features only and receive zero entropy credit.
External harvesting measurements are accepted only as authenticated hardware reports.
"""

from __future__ import annotations

import glob
import hashlib
import hmac
import json
import math
import platform
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any


def _read_float(path: str | Path) -> float | None:
    try:
        value = float(Path(path).read_text(encoding="ascii").strip())
        return value if math.isfinite(value) else None
    except (OSError, ValueError, UnicodeError):
        return None


def read_host_sensors(sys_root: str | Path = "/sys") -> dict[str, Any]:
    """Read actual Linux sysfs measurements; missing sensors remain null/empty."""
    root = Path(sys_root)
    thermal: list[float] = []
    for path in sorted(glob.glob(str(root / "class/thermal/thermal_zone*/temp"))):
        raw = _read_float(path)
        if raw is not None:
            thermal.append(raw / 1000.0 if abs(raw) > 1000 else raw)
    cpu_mhz: list[float] = []
    for path in sorted(glob.glob(str(root / "devices/system/cpu/cpu*/cpufreq/scaling_cur_freq"))):
        raw = _read_float(path)
        if raw is not None:
            cpu_mhz.append(raw / 1000.0 if raw > 10000 else raw)

    battery: dict[str, float | None] = {
        "battery_voltage_v": None,
        "battery_current_a": None,
        "battery_capacity_pct": None,
        "battery_power_w": None,
        "battery_energy_wh_signed": None,
        "battery_energy_remaining_wh": None,
    }
    supplies = sorted((root / "class/power_supply").glob("*")) if (root / "class/power_supply").exists() else []
    for supply in supplies:
        try:
            kind = (supply / "type").read_text(encoding="ascii").strip().lower() if (supply / "type").exists() else ""
        except OSError:
            continue
        if kind != "battery":
            continue
        voltage = _read_float(supply / "voltage_now")
        current = _read_float(supply / "current_now")
        power = _read_float(supply / "power_now")
        capacity = _read_float(supply / "capacity")
        energy = _read_float(supply / "energy_now")
        if voltage is not None:
            battery["battery_voltage_v"] = voltage / 1_000_000.0
        if current is not None:
            battery["battery_current_a"] = current / 1_000_000.0
        if power is not None:
            battery["battery_power_w"] = power / 1_000_000.0
        elif voltage is not None and current is not None:
            battery["battery_power_w"] = (voltage * current) / 1_000_000_000_000.0
        if capacity is not None:
            battery["battery_capacity_pct"] = capacity
        # energy_now is stored battery state, not harvested energy or signed flow.
        if energy is not None:
            battery["battery_energy_remaining_wh"] = energy / 1_000_000.0
        break

    return {
        "thermal_c": thermal,
        "cpu_frequency_mhz": cpu_mhz,
        **battery,
        "read_at_epoch_s": time.time(),
        "source": "Linux sysfs",
        "missing_values_are_null": True,
        "battery_energy_semantics": "remaining stored battery energy; not signed energy flow and not harvested-energy input",
    }


class StochasticaRuntime:
    """10 Hz host metrology and a 32-state deterministic nonlinear reservoir."""

    def __init__(self, sys_root: str | Path = "/sys", period_s: float = 0.1, calibration_ids: set[str] | None = None):
        if not 0.02 <= period_s <= 1.0:
            raise ValueError("period_s must be between 0.02 and 1.0 seconds")
        self.sys_root = Path(sys_root)
        self.period_s = period_s
        self.calibration_ids = {
            value.strip() for value in (calibration_ids or set()) if isinstance(value, str) and value.strip()
        }
        self.started = time.monotonic()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._ticks = 0
        self._last_tick = self.started
        self._last_interval_ms: float | None = None
        self._clock_model = {
            "w": [0.0, 0.0, 0.0],
            "p": [[1000.0, 0.0, 0.0], [0.0, 1000.0, 0.0], [0.0, 0.0, 1000.0]],
            "lambda": 0.995,
            "previous": None,
            "error": None,
            "prediction": None,
        }
        self._intervals: deque[float] = deque(maxlen=512)
        self._features: deque[dict[str, Any]] = deque(maxlen=512)
        self._learning_samples: deque[dict[str, Any]] = deque(maxlen=4096)
        self._reservoir = [0.0] * 32
        self._reservoir_steps = 0
        self._energy_samples: deque[dict[str, Any]] = deque(maxlen=4096)
        self._energy_totals = {"input_j": 0.0, "load_j": 0.0, "stored_delta_j": 0.0, "residual_j": 0.0}
        self._energy_sequences: dict[str, int] = {}
        self._feature_sequences: dict[tuple[str, str], int] = {}
        self._browser_feature_events = 0
        self._browser_feature_counts: dict[str, int] = {}

    @staticmethod
    def _rls_step(y: float, model: dict[str, Any]) -> None:
        if model["previous"] is None:
            model["previous"] = y
            return
        x = [1.0, model["previous"], model["previous"] ** 2]
        p = model["p"]
        px = [sum(p[i][j] * x[j] for j in range(3)) for i in range(3)]
        den = model["lambda"] + sum(x[i] * px[i] for i in range(3))
        k = [v / den for v in px]
        prediction = sum(x[i] * model["w"][i] for i in range(3))
        error = y - prediction
        xp = [sum(x[j] * p[j][i] for j in range(3)) for i in range(3)]
        model["w"] = [model["w"][i] + k[i] * error for i in range(3)]
        model["p"] = [[(p[i][j] - k[i] * xp[j]) / model["lambda"] for j in range(3)] for i in range(3)]
        model["error"] = error
        model["prediction"] = sum(model["w"][i] * (1.0 if i == 0 else y if i == 1 else y * y) for i in range(3))
        model["previous"] = y

    def _feature_vector(self, sensors: dict[str, Any], dt_ms: float) -> list[float]:
        thermal = sensors["thermal_c"]
        freq = sensors["cpu_frequency_mhz"]
        return [
            min(1.0, max(0.0, dt_ms / 1000.0)),
            min(1.0, max(0.0, (sum(thermal) / len(thermal) if thermal else 0.0) / 120.0)),
            min(1.0, max(0.0, (sum(freq) / len(freq) if freq else 0.0) / 5000.0)),
            min(1.0, max(0.0, (sensors.get("battery_voltage_v") or 0.0) / 6.0)),
            min(1.0, max(0.0, abs(sensors.get("battery_current_a") or 0.0) / 10.0)),
            min(1.0, max(0.0, (sensors.get("battery_capacity_pct") or 0.0) / 100.0)),
            min(1.0, max(0.0, abs(sensors.get("battery_power_w") or 0.0) / 100.0)),
        ]

    def _step_reservoir(self, features: list[float]) -> None:
        # Fixed nonlinear recurrence; this is computation, not energy harvesting.
        previous = self._reservoir
        updated = []
        for i in range(32):
            x = features[i % len(features)]
            recurrent = previous[(i * 7 + 3) % 32]
            cross = previous[(i * 13 + 11) % 32]
            bias = ((i * 37) % 17 - 8) / 32.0
            updated.append(math.tanh(0.62 * recurrent + 0.21 * cross + 0.85 * (x - 0.5) + bias))
        self._reservoir = updated
        self._reservoir_steps += 1

    def _run(self) -> None:
        sensors, look_again = {}, 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            dt_ms = max(0.0, (now - self._last_tick) * 1000.0)
            self._last_tick = now
            if now >= look_again:
                sensors = read_host_sensors(self.sys_root)
                # Android refuses all of them. Asking ten times a second would only empty its battery.
                look_again = 0.0 if any(value not in (None, []) for value in sensors.values()) else now + 60
            features = self._feature_vector(sensors, dt_ms)
            with self._lock:
                self._ticks += 1
                self._last_interval_ms = dt_ms
                self._intervals.append(dt_ms)
                self._rls_step(dt_ms, self._clock_model)
                self._step_reservoir(features)
                self._learning_samples.append(
                    {
                        "sample_id": time.time_ns(),
                        "at_epoch_s": time.time(),
                        "reservoir_state": list(self._reservoir),
                        "temporal_target": features[0],
                    }
                )
                self._features.append(
                    {
                        "at_epoch_s": time.time(),
                        "values": features,
                        "reservoir_norm": math.sqrt(sum(v * v for v in self._reservoir)),
                    }
                )
            self._stop.wait(self.period_s)

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="stochastica-runtime", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)

    def ingest_features(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("schema") != "stochastica.harvest.feature.batch.v1":
            raise ValueError("invalid browser feature batch schema")
        session_id = payload.get("session_id")
        events = payload.get("events")
        if not isinstance(session_id, str) or not 8 <= len(session_id) <= 80:
            raise ValueError("session_id must be an 8..80 character string")
        if not isinstance(events, list) or not 1 <= len(events) <= 64:
            raise ValueError("events must contain 1..64 feature records")
        allowed_sources = {
            "clock",
            "touch",
            "microphone",
            "ultrasound",
            "motion",
            "camera",
            "magnetometer",
            "host_thermal",
            "host_cpu_freq",
            "host_battery_voltage",
            "host_battery_current",
            "host_battery_capacity",
            "host_battery_power",
            "host_battery_energy",
            "external_harvest_power",
            "external_harvest_energy",
            "fortuna_context",
            "compute_noise",
            "worker_jitter",
            "os_csprng_context",
            "deterministic_reservoir",
            "host_telemetry",
        }
        checked = []
        for event in events:
            if not isinstance(event, dict) or event.get("schema") != "stochastica.harvest.feature.v1":
                raise ValueError("invalid feature event schema")
            source = event.get("source")
            sequence = event.get("sequence")
            value = event.get("value")
            wall_at = event.get("wall_at")
            if source not in allowed_sources:
                raise ValueError("unrecognized feature source")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
                raise ValueError("feature sequence must be a positive integer")
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 255:
                raise ValueError("feature value must be an integer byte")
            if isinstance(wall_at, bool) or not isinstance(wall_at, (int, float)) or not math.isfinite(wall_at):
                raise ValueError("feature wall_at must be a finite epoch-millisecond timestamp")
            if abs(time.time() - wall_at / 1000.0) > 300:
                raise ValueError("browser feature timestamp is stale or too far in the future")
            if event.get("entropy_credit_bits") != 0:
                raise ValueError("browser sensor features cannot receive entropy credit")
            checked.append((source, sequence, value, wall_at))
        with self._lock:
            proposed = dict(self._feature_sequences)
            for source, sequence, _value, _wall_at in checked:
                key = (session_id, source)
                if sequence <= proposed.get(key, 0):
                    raise ValueError("replayed or out-of-order browser feature")
                proposed[key] = sequence
            for source, sequence, value, wall_at in checked:
                self._feature_sequences[(session_id, source)] = sequence
                self._step_reservoir([value / 255.0])
                target = min(1.0, max(0.0, (self._last_interval_ms or self.period_s * 1000.0) / 1000.0))
                self._learning_samples.append(
                    {
                        "sample_id": time.time_ns(),
                        "at_epoch_s": wall_at / 1000.0,
                        "reservoir_state": list(self._reservoir),
                        "temporal_target": target,
                    }
                )
                self._browser_feature_events += 1
                self._browser_feature_counts[source] = self._browser_feature_counts.get(source, 0) + 1
                self._features.append(
                    {"at_epoch_s": wall_at / 1000.0, "source": source, "value": value, "session_id": session_id}
                )
        return {
            "accepted": True,
            "events": len(checked),
            "reservoir_steps": self._reservoir_steps,
            "entropy_credit_bits": 0,
        }

    def learning_samples(self) -> list[dict[str, Any]]:
        """Return bounded measured reservoir snapshots for native temporal training."""
        with self._lock:
            return [
                {
                    "sample_id": x["sample_id"],
                    "at_epoch_s": x["at_epoch_s"],
                    "reservoir_state": list(x["reservoir_state"]),
                    "temporal_target": x["temporal_target"],
                }
                for x in self._learning_samples
            ]

    def ingest_energy_sample(self, payload: dict[str, Any]) -> dict[str, Any]:
        required = (
            "source_id",
            "sequence",
            "observed_at_epoch_s",
            "source_voltage_v",
            "source_current_a",
            "load_voltage_v",
            "load_current_a",
            "sample_period_s",
        )
        if any(k not in payload for k in required):
            raise ValueError("required fields: " + ", ".join(required))
        source_id = payload["source_id"]
        if not isinstance(source_id, str) or not 1 <= len(source_id) <= 80:
            raise ValueError("source_id must be a 1..80 character string")
        sequence = payload["sequence"]
        observed_at = payload["observed_at_epoch_s"]
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ValueError("sequence must be a positive integer")
        if isinstance(observed_at, bool) or not isinstance(observed_at, (int, float)) or not math.isfinite(observed_at):
            raise ValueError("observed_at_epoch_s must be a finite epoch timestamp")
        if abs(time.time() - observed_at) > 300:
            raise ValueError("hardware measurement timestamp is stale or too far in the future")
        with self._lock:
            if sequence <= self._energy_sequences.get(source_id, 0):
                raise ValueError("replayed or out-of-order hardware sequence")
        nums = {k: payload[k] for k in required[3:]}
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in nums.values()):
            raise ValueError("electrical measurements must be finite numbers")
        if any(nums[k] < 0 for k in ("source_voltage_v", "source_current_a", "load_voltage_v", "load_current_a")):
            raise ValueError("voltage and current magnitudes must be non-negative")
        dt = nums["sample_period_s"]
        if not 0 < dt <= 60:
            raise ValueError("sample_period_s must be in (0, 60]")
        stored = payload.get("stored_energy_delta_j")
        if stored is not None and (
            isinstance(stored, bool) or not isinstance(stored, (int, float)) or not math.isfinite(stored)
        ):
            raise ValueError("stored_energy_delta_j must be a finite measured value")
        cpu_rail = payload.get("cpu_rail_power_w")
        if cpu_rail is not None and (
            isinstance(cpu_rail, bool)
            or not isinstance(cpu_rail, (int, float))
            or not math.isfinite(cpu_rail)
            or cpu_rail < 0
        ):
            raise ValueError("cpu_rail_power_w must be a finite non-negative measurement")
        input_w = nums["source_voltage_v"] * nums["source_current_a"]
        load_w = nums["load_voltage_v"] * nums["load_current_a"]
        input_j = input_w * dt
        load_j = load_w * dt
        stored_j = float(stored) if stored is not None else None
        residual_j = input_j - load_j - stored_j if stored_j is not None else None
        calibration_id = payload.get("calibration_id")
        if calibration_id is not None and (not isinstance(calibration_id, str) or len(calibration_id) > 120):
            raise ValueError("calibration_id must be a string of at most 120 characters")
        calibration_id = calibration_id.strip() if isinstance(calibration_id, str) else ""
        record = {
            "source_id": source_id,
            "sequence": sequence,
            "observed_at_epoch_s": float(observed_at),
            "received_at_epoch_s": time.time(),
            "sample_period_s": dt,
            "source_voltage_v": float(nums["source_voltage_v"]),
            "source_current_a": float(nums["source_current_a"]),
            "source_input_power_w": input_w,
            "source_input_energy_j": input_j,
            "load_voltage_v": float(nums["load_voltage_v"]),
            "load_current_a": float(nums["load_current_a"]),
            "load_output_power_w": load_w,
            "load_output_energy_j": load_j,
            "stored_energy_delta_j": stored_j,
            "conversion_residual_j": residual_j,
            "cpu_rail_power_w": float(cpu_rail) if cpu_rail is not None else None,
            "cpu_rail_energy_j": float(cpu_rail) * dt if cpu_rail is not None else None,
            "measurement_point": str(payload.get("measurement_point", "unspecified"))[:120],
            "calibration_id": calibration_id or None,
            "calibration_id_allowlisted": bool(calibration_id and calibration_id in self.calibration_ids),
        }
        with self._lock:
            if sequence <= self._energy_sequences.get(source_id, 0):
                raise ValueError("replayed or out-of-order hardware sequence")
            self._energy_samples.append(record)
            self._energy_sequences[source_id] = sequence
            self._energy_totals["input_j"] += input_j
            self._energy_totals["load_j"] += load_j
            if stored_j is not None:
                self._energy_totals["stored_delta_j"] += stored_j
            if residual_j is not None:
                self._energy_totals["residual_j"] += residual_j
        return record

    def status(self) -> dict[str, Any]:
        sensors = read_host_sensors(self.sys_root)
        with self._lock:
            intervals = list(self._intervals)
            latest_energy = self._energy_samples[-1] if self._energy_samples else None
            energy_age = max(0.0, time.time() - latest_energy["received_at_epoch_s"]) if latest_energy else None
            return {
                "state": "LIVE" if self._thread and self._thread.is_alive() else "STOPPED",
                "keep_alive": bool(self._thread and self._thread.is_alive()),
                "ticks": self._ticks,
                "period_ms": self.period_s * 1000.0,
                "uptime_seconds": max(0.0, time.monotonic() - self.started),
                "last_tick_age_s": max(0.0, time.monotonic() - self._last_tick),
                "temporal_model": {
                    "predicted_interval_ms": self._clock_model["prediction"],
                    "prediction_error_ms": self._clock_model["error"],
                    "sample_count": len(intervals),
                    "method": "recursive least squares; measured monotonic intervals",
                },
                "reservoir": {
                    "algorithm": "32-state deterministic tanh reservoir",
                    "steps": self._reservoir_steps,
                    "browser_feature_events": self._browser_feature_events,
                    "browser_feature_counts": dict(self._browser_feature_counts),
                    "state_norm": math.sqrt(sum(v * v for v in self._reservoir)),
                    "state": list(self._reservoir),
                    "entropy_credit_bits": 0,
                    "learning_samples": len(self._learning_samples),
                },
                "host_sensors": sensors,
                "energy_harvester": {
                    "status": (
                        "CALIBRATION_ID_ALLOWLISTED"
                        if energy_age is not None
                        and energy_age <= 5.0
                        and latest_energy.get("calibration_id_allowlisted")
                        else "AUTHENTICATED_UNVERIFIED"
                        if energy_age is not None and energy_age <= 5.0
                        else "STALE"
                        if latest_energy
                        else "NOT_CONNECTED"
                    ),
                    "latest_age_s": energy_age,
                    "calibration_allowlist_configured": bool(self.calibration_ids),
                    "calibration_policy": "allowlist match is operator configuration only; it does not independently validate a calibration certificate or instrument accuracy",
                    "samples": len(self._energy_samples),
                    "latest": latest_energy,
                    "totals": dict(self._energy_totals),
                    "net_energy_positive_computation_claim": False,
                    "reason": "requires calibrated external source/load/storage measurements and a measured CPU rail; host battery telemetry is not an energy harvester",
                },
                "security": {
                    "sensor_entropy_credit_bits": 0,
                    "sp800_90b_validated": False,
                    "os_cs_rng_remains_authoritative": True,
                },
                "platform": {"system": platform.system(), "machine": platform.machine()},
            }


def verify_harvester_signature(payload: dict[str, Any], signature: str, secret: str) -> bool:
    if len(secret.encode("utf-8")) < 32 or not isinstance(signature, str) or not signature.startswith("sha256="):
        return False
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
