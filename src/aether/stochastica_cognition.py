"""STOCHASTICA COGNITION Ω: trainable temporal reservoir readout."""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from pathlib import Path
from typing import Any


class StochasticaCognition:
    STATE_SIZE = 32
    FORGETTING = 0.995
    INITIAL_COVARIANCE = 1000.0

    def __init__(self, weights_path: str | Path | None = None):
        self.path = Path(weights_path) if weights_path else None
        self._lock = threading.RLock()
        self.weights = [0.0] * 33
        self.covariance = [[self.INITIAL_COVARIANCE if i == j else 0.0 for j in range(33)] for i in range(33)]
        self.training_samples = 0
        self.last_sample_id = 0
        self.rmse: float | None = None
        self.last_prediction: float | None = None
        self._load()

    def _load(self):
        if not self.path or not self.path.is_file():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            w = d.get("weights")
            p = d.get("covariance")
            if d.get("schema") != "stochastica.cognition.weights.v1" or not isinstance(w, list) or len(w) != 33:
                return
            if not isinstance(p, list) or len(p) != 33 or any(not isinstance(x, list) or len(x) != 33 for x in p):
                return
            if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in w):
                return
            if not all(isinstance(x, (int, float)) and math.isfinite(x) for row in p for x in row):
                return
            self.weights = [float(x) for x in w]
            self.covariance = [[float(x) for x in row] for row in p]
            self.training_samples = max(0, int(d.get("training_samples", 0)))
            self.last_sample_id = max(0, int(d.get("last_sample_id", 0)))
            rmse = d.get("rmse")
            self.rmse = float(rmse) if isinstance(rmse, (int, float)) and math.isfinite(rmse) else None
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return

    def _persist(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": "stochastica.cognition.weights.v1",
            "algorithm": "32-state ESN temporal readout with recursive least squares",
            "weights": self.weights,
            "covariance": self.covariance,
            "training_samples": self.training_samples,
            "last_sample_id": self.last_sample_id,
            "rmse": self.rmse,
            "qualification_state": (
                "UNTRAINED"
                if self.training_samples == 0
                else "WARMING"
                if self.training_samples < 100
                else "TRAINED_UNQUALIFIED"
            ),
            "learning_protocol": "incremental RLS with sample-ID replay guard",
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, separators=(",", ":"), allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _vector(sample: dict[str, Any]) -> list[float] | None:
        state = sample.get("reservoir_state")
        if not isinstance(state, list) or len(state) != 32:
            return None
        if any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > 1.000001
            for v in state
        ):
            return None
        return [1.0] + [float(v) for v in state]

    def train(self, samples: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(samples, list):
            raise ValueError("training samples must be a list")
        clean = []
        for item in samples[-4096:]:
            if not isinstance(item, dict):
                continue
            x = self._vector(item)
            y = item.get("temporal_target")
            sid = item.get("sample_id")
            if (
                x is None
                or isinstance(y, bool)
                or not isinstance(y, (int, float))
                or not math.isfinite(y)
                or not 0 <= y <= 1
            ):
                continue
            if isinstance(sid, bool) or not isinstance(sid, int) or sid < 1:
                continue
            clean.append((sid, x, float(y)))
        clean.sort(key=lambda row: row[0])
        with self._lock:
            new = [row for row in clean if row[0] > self.last_sample_id]
            previous = [row for row in clean if row[0] <= self.last_sample_id]
            if self.last_sample_id == 0 and len(new) < 10:
                raise ValueError("at least 10 valid measured reservoir samples are required before initial training")
            if not new:
                raise ValueError("no new measured reservoir samples since the previous training update")
            pairs = []
            if previous:
                pairs.append((previous[-1][1], new[0][2]))
            pairs.extend((new[i][1], new[i + 1][2]) for i in range(len(new) - 1))
            if not pairs:
                raise ValueError("not enough new samples to form a temporal training pair")
            errors = []
            for x, target in pairs:
                p = self.covariance
                px = [sum(p[a][b] * x[b] for b in range(33)) for a in range(33)]
                den = self.FORGETTING + sum(x[a] * px[a] for a in range(33))
                if not math.isfinite(den) or den <= 1e-12:
                    continue
                gain = [v / den for v in px]
                pred = sum(self.weights[a] * x[a] for a in range(33))
                err = target - pred
                errors.append(err * err)
                self.weights = [self.weights[a] + gain[a] * err for a in range(33)]
                xp = [sum(x[b] * p[b][a] for b in range(33)) for a in range(33)]
                self.covariance = [
                    [(p[a][b] - gain[a] * xp[b]) / self.FORGETTING for b in range(33)] for a in range(33)
                ]
                self.training_samples += 1
            if not errors:
                raise ValueError("no numerically stable training pairs were available")
            self.last_sample_id = max(row[0] for row in new)
            self.rmse = math.sqrt(sum(errors) / len(errors))
            self._persist()
            return self.status()

    def status(self, cpu_count: int | None = None) -> dict[str, Any]:
        with self._lock:
            digest = hashlib.sha256(json.dumps(self.weights, separators=(",", ":")).encode()).hexdigest()
            return {
                "name": "STOCHASTICA-ESN-32",
                "algorithm": "32-state deterministic nonlinear reservoir + trained RLS temporal readout",
                "state_size": 32,
                "weights": self.weights[:],
                "weights_sha256": digest,
                "weight_norm": math.sqrt(sum(v * v for v in self.weights)),
                "training_samples": self.training_samples,
                "last_sample_id": self.last_sample_id,
                "rmse": self.rmse,
                "predicted_interval_ms": self.last_prediction,
                "cpu_count": max(1, int(cpu_count or os.cpu_count() or 1)),
                "sensor_entropy_credit_bits": 0,
                "qualification_state": (
                    "UNTRAINED"
                    if self.training_samples == 0
                    else "WARMING"
                    if self.training_samples < 100
                    else "TRAINED_UNQUALIFIED"
                ),
                "learning_protocol": "incremental RLS with sample-ID replay guard",
                "language_generation": "configured local Ollama model; separate from reservoir readout",
            }

    def predict_interval_ms(self, state: list[float]) -> float | None:
        x = self._vector({"reservoir_state": state})
        if x is None:
            return None
        with self._lock:
            value = sum(self.weights[i] * x[i] for i in range(33))
            if not math.isfinite(value):
                return None
            self.last_prediction = min(1000.0, max(0.0, value * 1000.0))
            return self.last_prediction
