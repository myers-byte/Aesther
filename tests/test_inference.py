"""The AI engine against a stand-in for llama-server, and against the real one when it is installed."""

import os
import sys
import textwrap

import pytest

from aether.ai import AIError
from aether.inference import InferenceEngine

FAKE = """
import json, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
args = sys.argv[1:]
SPEED = {"none": 10.0, "CUDA0": 90.0, "Vulkan0": 5.0}
if "--list-devices" in args:
    print("Available devices:")
    print("  CUDA0: Test GPU (8000 MiB, 7000 MiB free)")
    print("  Vulkan0: Slow GPU (100 MiB, 90 MiB free)")
    sys.exit()
get = lambda name: args[args.index(name) + 1]
device, key = get("--device"), open(get("--api-key-file")).read()
if "broken" in get("-m") and device == "CUDA0":
    sys.exit("out of memory")
print(f"load_tensors: offloaded {0 if 'refuses' in get('-m') else 5}/5 layers to GPU" if get("-ngl") != "0" else "cpu", flush=True)
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, code, body):
        data = json.dumps(body).encode(); self.send_response(code); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self): self.reply(200, {"status": "ok"})
    def do_POST(self):
        if self.headers["Authorization"] != "Bearer " + key: return self.reply(401, {})
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.reply(200, {"choices": [{"message": {"content": "re: " + asked["messages"][-1]["content"]}}], "usage": {"completion_tokens": 3}, "timings": {"predicted_per_second": SPEED[device]}})
HTTPServer(("127.0.0.1", int(get("--port"))), Handler).serve_forever()
"""


@pytest.fixture
def engine(tmp_path):
    program = tmp_path / "llama-server"
    program.write_text(f"#!{sys.executable}\n" + textwrap.dedent(FAKE))
    program.chmod(0o755)
    models = tmp_path / "models"
    models.mkdir()
    for name in ("good.gguf", "broken.gguf", "refuses.gguf"):
        (models / name).touch()
    (models / "link.gguf").symlink_to("/etc/passwd")
    engine = InferenceEngine(tmp_path / "ai", models, str(program), port=18788)
    yield engine
    engine.stop()


ASK = [{"role": "user", "content": "hello"}]


def test_devices_come_from_the_engine_itself(engine):
    found = {name: [item["id"] for item in items] for name, items in engine.devices().items()}
    assert found == {"cuda": ["CUDA0"], "rocm": [], "vulkan": ["Vulkan0"], "cpu": ["none"]}
    assert engine.list_models() == ["broken.gguf", "good.gguf", "refuses.gguf"]


@pytest.mark.parametrize("backend", ["cpu", "cuda", "vulkan"])
def test_the_user_picks_the_processor(engine, backend):
    started = engine.start("good.gguf", backend)
    assert started["backend"] == backend and started["gpu_layers"] == (0 if backend == "cpu" else 5)
    answer = engine.chat(ASK)
    assert (answer["text"], answer["backend"]) == ("re: hello", backend)
    assert oct((engine.root / "engine.key").stat().st_mode & 0o777) == "0o600"


def test_auto_picks_by_measured_speed(engine):
    started = engine.start("good.gguf")
    assert started["backend"] == "cuda"
    assert started["measured"]["vulkan"]["tokens_per_second"] < started["measured"]["cpu"]["tokens_per_second"]
    assert engine.start("broken.gguf")["backend"] == "cpu"  # the GPU failed, so the next fastest that works


def test_a_missing_or_failing_gpu_is_an_error_not_a_silent_fallback(engine):
    with pytest.raises(AIError, match="no AMD ROCm device"):
        engine.start("good.gguf", "rocm")
    with pytest.raises(AIError, match="out of memory"):
        engine.start("broken.gguf", "cuda")
    with pytest.raises(AIError, match="put no layers"):
        engine.start("refuses.gguf", "cuda")
    assert engine.status()["running"] is None
    with pytest.raises(AIError, match="start an AI model"):
        engine.chat(ASK)


@pytest.mark.parametrize("model", ["../models/good.gguf", "/etc/passwd", "link.gguf", "none.gguf", None])
def test_only_models_in_the_folder_can_be_loaded(engine, model):
    with pytest.raises(AIError, match=r"choose a \.gguf model"):
        engine.start(model, "cpu")


@pytest.mark.parametrize("messages", [[], "hi", [{"role": "root", "content": "x"}], [{"role": "user", "content": " "}]])
def test_conversations_are_checked(engine, messages):
    with pytest.raises(AIError, match="messages must be"):
        engine.chat(messages)


@pytest.mark.skipif(not os.environ.get("AETHER_TEST_MODEL"), reason="set AETHER_TEST_MODEL and AETHER_LLAMA_SERVER")
def test_real_llama_cpp(tmp_path):
    folder, name = os.path.split(os.environ["AETHER_TEST_MODEL"])
    engine = InferenceEngine(tmp_path / "ai", folder, port=18789)
    try:
        for backend in os.environ["AETHER_TEST_BACKENDS"].split(","):
            started = engine.start(name, backend, 512)
            assert started["backend"] == backend and (backend == "cpu" or started["gpu_layers"] > 0), started
            answer = engine.chat(ASK, 16)
            assert answer["tokens"] > 0 and answer["tokens_per_second"] > 0, answer
            print(backend, started["device"], answer["tokens_per_second"], "tokens/s")
        measured = engine.start(name, "auto", 512)["measured"]
        assert set(os.environ["AETHER_TEST_BACKENDS"].split(",")) <= set(measured)
    finally:
        engine.stop()
