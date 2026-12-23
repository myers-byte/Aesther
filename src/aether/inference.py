"""Local AI on the processor the user picks: CPU, NVIDIA CUDA, AMD ROCm or Vulkan.

AETHER runs llama.cpp's server on this machine only. What can be chosen comes from asking
that program which devices it can use, not from guessing at drivers. If the chosen processor
cannot be used, starting fails; it never falls back to the CPU without saying so.
"""

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .ai import AIError

BACKENDS = {"cuda": "NVIDIA CUDA", "rocm": "AMD ROCm", "vulkan": "Vulkan, any GPU", "cpu": "CPU"}
PREFIXES = {"cuda": ("CUDA",), "rocm": ("ROCm", "HIP"), "vulkan": ("Vulkan",)}
BENCHMARK_PROMPT = "Write one sentence about the sea."


class InferenceEngine:
    def __init__(self, root, models=None, binary=None, port=None):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.models = Path(models or os.environ.get("AETHER_MODEL_DIR", self.root / "models"))
        self.binary = binary or os.environ.get("AETHER_LLAMA_SERVER") or shutil.which("llama-server")
        self.port = int(port or os.environ.get("AETHER_LLAMA_PORT", "8788"))
        self.log = self.root / "engine.log"
        self.process = self.running = None
        self._key = secrets.token_hex(24)
        self._lock = threading.RLock()

    # --- what is available --------------------------------------------------

    def devices(self):
        """Devices this llama.cpp build can really use, keyed by backend."""
        found = {name: [] for name in BACKENDS}
        if not self.binary:
            return found
        try:
            result = subprocess.run([self.binary, "--list-devices"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as error:
            raise AIError(f"the AI engine could not list devices: {error}", 503) from error
        found["cpu"].append({"id": "none", "name": "this computer's CPU"})
        for line in result.stdout.splitlines():
            match = re.match(r"\s+([A-Za-z]+)(\d+): (.+)", line)
            for backend, prefixes in PREFIXES.items():
                if match and match[1] in prefixes:
                    found[backend].append({"id": match[1] + match[2], "name": match[3].strip()})
        return found

    def list_models(self):
        if not self.models.is_dir():
            return []
        return sorted(
            str(path.relative_to(self.models)) for path in self.models.rglob("*.gguf") if not path.is_symlink()
        )

    def status(self):
        with self._lock:
            if self.process and self.process.poll() is not None:
                self.process = self.running = None
            return {
                "installed": bool(self.binary),
                "running": self.running,
                "backends": {
                    name: {"label": BACKENDS[name], "devices": items} for name, items in self.devices().items()
                },
                "models": self.list_models(),
                "model_folder": str(self.models),
            }

    # --- running ------------------------------------------------------------

    def start(self, model, backend="auto", context=4096):
        if model not in self.list_models():
            raise AIError(f"choose a .gguf model from {self.models}", 400)
        if type(context) is not int or not 256 <= context <= 131072:
            raise AIError("context must be from 256 to 131072", 400)
        if not self.binary:
            raise AIError("install llama.cpp, or set AETHER_LLAMA_SERVER to its llama-server program", 409)
        with self._lock:
            if backend == "auto":
                return self._fastest(model, context)
            if backend not in BACKENDS:
                raise AIError(f"backend must be auto, {', '.join(BACKENDS)}", 400)
            return self._start(model, backend, context)

    def _start(self, model, backend, context):
        devices = self.devices()[backend]
        if not devices:
            raise AIError(f"this llama.cpp build and computer have no {BACKENDS[backend]} device", 409)
        self.stop()
        key_file = self.root / "engine.key"
        key_file.touch(mode=0o600)
        key_file.write_text(self._key)
        command = [self.binary, "-m", str(self.models / model), "--host", "127.0.0.1", "--port", str(self.port)]
        command += ["-c", str(context), "--api-key-file", str(key_file), "--device", devices[0]["id"]]
        # Level 4 includes the line that says how many layers really went to the GPU.
        command += ["-ngl", "0" if backend == "cpu" else "999", "-lv", "4"]
        with self.log.open("wb") as log:
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        try:
            self._wait_ready()
            offloaded = re.search(r"offloaded (\d+)/(\d+) layers", self.log.read_text(errors="replace"))
            layers = int(offloaded[1]) if offloaded else 0
            if backend != "cpu" and not layers:
                raise AIError(f"the engine started but put no layers on {devices[0]['name']}; see {self.log}", 409)
        except BaseException:
            self.stop()
            raise
        self.running = {"model": model, "backend": backend, "device": devices[0]["name"], "gpu_layers": layers}
        self.running["context"] = context
        return dict(self.running)

    def _wait_ready(self, timeout=600):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                tail = self.log.read_text(errors="replace")[-400:].strip()
                raise AIError(f"the AI engine stopped while loading the model: {tail}", 409)
            try:
                if self._request("/health", timeout=5).get("status") == "ok":
                    return
            except AIError:
                pass  # still loading
            time.sleep(0.1)
        raise AIError("the model did not load in time", 504)

    def stop(self):
        with self._lock:
            process, self.process, self.running = self.process, None, None
            if process and process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
        return {"stopped": True}

    def _request(self, path, payload=None, timeout=300):
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + self._key}
        data = None if payload is None else json.dumps(payload).encode()
        try:
            with urlopen(Request(f"http://127.0.0.1:{self.port}{path}", data, headers), timeout=timeout) as response:
                return json.loads(response.read(4_000_000))
        except HTTPError as error:
            with error:
                raise AIError(
                    f"the AI engine returned {error.code}: {error.read(300).decode(errors='replace')}", 502
                ) from None
        except (URLError, OSError, json.JSONDecodeError) as error:
            raise AIError(f"the AI engine did not answer: {error}", 503) from error

    def chat(self, messages, max_tokens=512):
        """Answer a conversation. ``messages`` is a list of role and content, newest last."""
        roles = ("system", "user", "assistant")
        if (
            not isinstance(messages, list)
            or not 1 <= len(messages) <= 64
            or not all(
                isinstance(item, dict)
                and set(item) == {"role", "content"}
                and item["role"] in roles
                and isinstance(item["content"], str)
                and item["content"].strip()
                for item in messages
            )
            or sum(len(item["content"]) for item in messages) > 100_000
        ):
            raise AIError("messages must be 1 to 64 items, each with a role and some text", 400)
        if type(max_tokens) is not int or not 1 <= max_tokens <= 8192:
            raise AIError("max_tokens must be from 1 to 8192", 400)
        if self.running is None:
            raise AIError("start an AI model first", 409)
        result = self._request(
            "/v1/chat/completions", {"messages": messages, "max_tokens": max_tokens, "stream": False}
        )
        timings = result.get("timings", {})
        return {
            "text": result["choices"][0]["message"]["content"],
            "tokens": result.get("usage", {}).get("completion_tokens"),
            "tokens_per_second": round(timings.get("predicted_per_second", 0), 1),
            "backend": self.running["backend"],
            "device": self.running["device"],
        }

    def benchmark(self, model, context=2048):
        """Run the same prompt on every available processor and report the measured speed of each."""
        if model not in self.list_models():
            raise AIError(f"choose a .gguf model from {self.models}", 400)
        results = {}
        with self._lock:
            for backend, devices in self.devices().items():
                if not devices:
                    continue
                try:
                    self._start(model, backend, context)
                    ask = [{"role": "user", "content": BENCHMARK_PROMPT}]
                    self.chat(ask, 8)  # warm up: the first run includes shader and cache setup
                    results[backend] = {"device": devices[0]["name"], **self._speed(self.chat(ask, 64))}
                except AIError as error:
                    results[backend] = {"device": devices[0]["name"], "error": str(error)}
            self.stop()
        return results

    @staticmethod
    def _speed(answer):
        return {"tokens_per_second": answer["tokens_per_second"], "tokens": answer["tokens"]}

    def _fastest(self, model, context):
        """Pick by measurement: a small GPU can be slower than the CPU."""
        results = self.benchmark(model, min(context, 2048))
        working = {name: item["tokens_per_second"] for name, item in results.items() if "error" not in item}
        if not working:
            raise AIError("no processor could run this model: " + json.dumps(results)[:400], 409)
        return {**self._start(model, max(working, key=working.get), context), "measured": results}
