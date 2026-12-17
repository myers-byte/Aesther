from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_compose_hardening_requires_nats_token_and_isolates_ollama():
    base = yaml.safe_load((ROOT / "compose.yaml").read_text())
    hardening = yaml.safe_load((ROOT / "compose.hardening.yaml").read_text())
    assert "redis" not in base["services"]
    assert "ports" not in base["services"]["ollama"]
    assert base["services"]["ollama"]["image"] != "ollama/ollama:latest"
    assert hardening["services"]["nats"]["command"][-2:] == [
        "--auth", "${NATS_TOKEN:?set NATS_TOKEN in .env}"
    ]
    assert hardening["services"]["control-center"]["environment"]["AETHER_NATS_TOKEN"] == "${NATS_TOKEN:?set NATS_TOKEN in .env}"
    assert hardening["services"]["control-center"]["environment"]["AETHER_OPERATOR_TOKEN"] == "${AETHER_OPERATOR_TOKEN:?set AETHER_OPERATOR_TOKEN in .env}"
    for service in ("agent-orchestrator", "cpu-worker", "gpu-worker"):
        assert hardening["services"][service]["environment"]["NATS_TOKEN"] == "${NATS_TOKEN:?set NATS_TOKEN in .env}"
    assert hardening["services"]["ollama"]["networks"] == ["ai-backend"]
    assert hardening["networks"]["ai-backend"]["internal"] is True
    assert "ai-backend" in hardening["services"]["control-center"]["networks"]
