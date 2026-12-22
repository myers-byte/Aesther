# AI runtime

`make compose-ai` starts Ollama for CPU inference on the internal Compose network. The control plane exposes `GET /api/ai/status` and the token-protected `POST /api/ai/generate`.

`model-registry.json` is the local model manifest. `python scripts/model_registry.py` verifies path, format and SHA-256. No model weights are bundled, and pulling a model is an operator task.
