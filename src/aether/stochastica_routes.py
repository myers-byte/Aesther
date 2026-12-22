"""STOCHASTICA workspace routes: telemetry, measured energy, training and chat."""

import json
import math
import os

from .stochastica_runtime import verify_harvester_signature

MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_ITEMS = 8
MAX_HISTORY_CHARS = 500

SYSTEM_PROMPT = (
    "You are STOCHASTICA COGNITION Ω, a local research assistant embedded in a measured reservoir-computing system. "
    "Use runtime context as measured telemetry, not as proof of consciousness, general intelligence, physical entropy, "
    "or energy harvesting. "
    "The native ESN readout predicts temporal dynamics; it is not itself a language model. Be explicit about "
    "uncertainty. "
    "Do not claim sensor noise trains language weights or that random seeds create intelligence. No tools or host "
    "actions are available. "
    "Apply a bounded evidence-first meta-cognitive cycle: identify observations, form a tentative explanation, "
    "challenge it against the telemetry and alternatives, then revise or abstain. Do not expose private "
    "chain-of-thought; provide only concise evidence and uncertainty.\n\n"
)
REVIEW_PROMPT = (
    "You are the bounded meta-cognitive verification pass for STOCHASTICA COGNITION Ω. "
    "Audit the draft for unsupported claims, contradictions, confusion between OS-CSPRNG seed material and fresh "
    "entropy, mistaking reservoir prediction for language understanding, and overconfidence. Correct errors and "
    "produce the final answer only. Do not expose private chain-of-thought.\n\nREQUEST CONTEXT:\n"
)


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _finite(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def cognition_status(h):
    runtime_state = h.runtime.status()
    h.cognition.predict_interval_ms((runtime_state.get("reservoir") or {}).get("state", []))
    unavailable = {"available": False, "model_configured": False}
    try:
        language = h.ai.status() if h.ai is not None else unavailable
    except Exception as error:
        language = {
            "available": False,
            "model_configured": bool(getattr(h.ai, "model", "")),
            "error": str(error),
        }
    samples = h.runtime.learning_samples()
    model = h.cognition.status()
    return 200, {
        "model": model,
        "language_runtime": language,
        "runtime": runtime_state,
        "available_training_samples": len(samples),
        "new_training_samples": sum(item["sample_id"] > model["last_sample_id"] for item in samples),
    }


def ingest_features(h, data):
    return 202, h.runtime.ingest_features(data)


def ingest_energy_sample(h, data):
    """External hardware has no browser origin; a separate HMAC gate authenticates it."""
    secret = os.environ.get("AETHER_HARVESTER_HMAC_KEY", "")
    if not secret:
        return 503, {
            "error": "external harvester ingestion is disabled; configure AETHER_HARVESTER_HMAC_KEY (32+ bytes)"
        }
    if not verify_harvester_signature(data, h.headers.get("X-Harvester-Signature", ""), secret):
        return 401, {"error": "invalid external harvester signature"}
    record = h.runtime.ingest_energy_sample(data)
    h.store.audit(
        "authenticated_harvester",
        "energy_sample",
        str(data.get("source_id", "unknown")),
        {
            "input_j": record["source_input_energy_j"],
            "load_j": record["load_output_energy_j"],
            "calibration_id": record["calibration_id"],
        },
    )
    return 202, {"accepted": True, "record": record}


def train(h, data):
    model = h.cognition.train(h.runtime.learning_samples())
    h.store.audit(
        "stochastica_cognition",
        "train",
        "temporal-readout",
        {"training_samples": model["training_samples"], "weights_sha256": model["weights_sha256"]},
    )
    return 200, {"ok": True, "model": model}


def _conversation(history):
    if not isinstance(history, list) or len(history) > MAX_HISTORY_ITEMS:
        raise ValueError(f"history must contain at most {MAX_HISTORY_ITEMS} messages")
    lines = []
    for item in history:
        content = item.get("content") if isinstance(item, dict) else None
        if (
            not isinstance(content, str)
            or item.get("role") not in {"user", "assistant"}
            or not content.strip()
            or len(content) > MAX_HISTORY_CHARS
        ):
            raise ValueError(f"each history item must have role user/assistant and 1..{MAX_HISTORY_CHARS} characters")
        lines.append(item["role"].upper() + ": " + content)
    return "\n".join(lines)


def _model_options(data, cpu_count):
    threads = data.get("cpu_threads", min(2, cpu_count))
    context = data.get("num_ctx", 2048)
    temperature = data.get("temperature", 0.2)
    top_p = data.get("top_p", 0.9)
    if not _integer(threads, 1, min(64, cpu_count)):
        raise ValueError("cpu_threads must be an integer within the available CPU count")
    if not _integer(context, 512, 8192):
        raise ValueError("num_ctx must be an integer from 512 to 8192")
    if not _finite(temperature, 0, 1.5):
        raise ValueError("temperature must be a finite number from 0 to 1.5")
    if not _finite(top_p, 0.1, 1):
        raise ValueError("top_p must be a finite number from 0.1 to 1")
    return {"num_thread": threads, "num_ctx": context, "temperature": float(temperature), "top_p": float(top_p)}


def chat(h, data):
    message = data.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE_CHARS:
        raise ValueError(f"message must contain 1..{MAX_MESSAGE_CHARS} characters")
    reflect = data.get("reflect", True)
    if not isinstance(reflect, bool):
        raise ValueError("reflect must be a boolean")
    conversation = _conversation(data.get("history", []))
    cpu_count = max(1, os.cpu_count() or 1)
    options = _model_options(data, cpu_count)

    runtime_state = h.runtime.status()
    reservoir = runtime_state.get("reservoir") or {}
    h.cognition.predict_interval_ms(reservoir.get("state", []))
    model = h.cognition.status(cpu_count)
    context = {
        "model": model["name"],
        "trained_samples": model["training_samples"],
        "readout_rmse": model["rmse"],
        "weight_sha256": model["weights_sha256"],
        "predicted_interval_ms": model["predicted_interval_ms"],
        "reservoir_steps": reservoir.get("steps", 0),
        "browser_feature_events": reservoir.get("browser_feature_events", 0),
        "temporal_method": (runtime_state.get("temporal_model") or {}).get("method"),
        "sensor_entropy_credit_bits": 0,
    }
    prompt = (
        f"{SYSTEM_PROMPT}STOCHASTICA CONTEXT: {json.dumps(context, separators=(',', ':'))}"
        f"\n\nRECENT CONVERSATION:\n{conversation}\n\nUSER: {message}"
    )
    generated = h.ai.generate(prompt, options=options)
    answer = generated.get("response", "")
    tokens = generated.get("eval_count") or 0
    if reflect:
        review = f"{REVIEW_PROMPT}{prompt[:3200]}\n\nDRAFT TO REVIEW:\n{answer[:3500]}"
        reviewed = h.ai.generate(review, options=options)
        answer = reviewed.get("response", answer)
        tokens += reviewed.get("eval_count") or 0
    return 200, {
        "ok": True,
        "model": generated.get("model"),
        "response": answer,
        "eval_count": tokens,
        "reflection_passes": 2 if reflect else 1,
        "cognition": context,
        "cpu_parameters": options,
    }


# Training and chat are reachable only through the loopback control plane.
LOCAL_ONLY_ROUTES = {"/stochastica/cognition/train": train, "/stochastica/cognition/chat": chat}
