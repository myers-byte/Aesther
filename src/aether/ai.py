"""Small, bounded client for an explicitly configured local Ollama runtime."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class AIError(RuntimeError):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


class OllamaClient:
    def __init__(self, base_url=None, model=None):
        self.base_url = (base_url or os.environ.get("AETHER_OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.model = (model if model is not None else os.environ.get("AETHER_OLLAMA_MODEL", "")).strip()
        parsed = urlsplit(self.base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("AETHER_OLLAMA_URL must be an HTTP(S) URL")

    def _request(self, path, payload=None, timeout=5, max_bytes=2_000_000):
        data = None if payload is None else json.dumps(payload).encode()
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.base_url + path, data=data, headers=headers, method="GET" if data is None else "POST")
        try:
            with urlopen(request, timeout=timeout) as response:
                raw = response.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise AIError("Ollama response exceeded the size limit", 502)
                return json.loads(raw)
        except HTTPError as error:
            detail = error.read(2048).decode("utf-8", errors="replace")
            raise AIError(f"Ollama returned HTTP {error.code}: {detail}", 502) from error
        except URLError as error:
            raise AIError(f"Ollama is unavailable: {error.reason}", 503) from error
        except (TimeoutError, OSError) as error:
            raise AIError(f"Ollama request failed: {error}", 503) from error
        except json.JSONDecodeError:
            raise AIError("Ollama returned invalid JSON", 502) from None

    def status(self):
        result = self._request("/api/tags")
        models = [item.get("name", "") for item in result.get("models", []) if item.get("name")]
        return {
            "available": True,
            "configured_model": self.model or None,
            "model_configured": bool(self.model),
            "model_available": self.model in models if self.model else False,
            "models": models,
            "runtime": "ollama-local",
        }

    def generate(self, prompt, options=None):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
            raise AIError("Prompt must contain 1–8000 characters", 400)
        if not self.model:
            raise AIError("Set AETHER_OLLAMA_MODEL and pull that model before generating", 409)
        status = self.status()
        if self.model not in status["models"]:
            raise AIError("Configured model is not downloaded; pull it with ollama pull " + self.model, 409)
        payload = {"model": self.model, "prompt": prompt, "stream": False}
        if options is not None:
            if not isinstance(options, dict):
                raise AIError("Inference options must be an object", 400)
            payload["options"] = options
        result = self._request("/api/generate", payload, timeout=180)
        return {
            "model": self.model,
            "response": result.get("response", ""),
            "done": bool(result.get("done", False)),
            "total_duration": result.get("total_duration"),
            "eval_count": result.get("eval_count"),
        }
