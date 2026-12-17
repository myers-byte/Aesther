from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_compose_hardening_requires_auth_and_isolates_ollama():
    base = yaml.safe_load((ROOT / "compose.yaml").read_text())
    hardening = yaml.safe_load((ROOT / "compose.hardening.yaml").read_text())
    assert "redis" not in base["services"]
    assert "ports" not in base["services"]["ollama"]
    assert base["services"]["ollama"]["image"] != "ollama/ollama:latest"
    command = hardening["services"]["nats"]["command"]
    assert "--auth" in command
    assert "--http_port=8222" in command
    assert command[-1] == "${NATS_TOKEN:?set NATS_TOKEN in .env}"
    control_env = hardening["services"]["control-center"]["environment"]
    assert control_env["AETHER_NATS_TOKEN"] == "${NATS_TOKEN:?set NATS_TOKEN in .env}"
    assert control_env["AETHER_OPERATOR_TOKEN"] == "${AETHER_OPERATOR_TOKEN:?set AETHER_OPERATOR_TOKEN in .env}"
    for service in ("agent-orchestrator", "cpu-worker"):
        assert hardening["services"][service]["environment"]["NATS_TOKEN"] == "${NATS_TOKEN:?set NATS_TOKEN in .env}"
    assert hardening["services"]["ollama"]["networks"] == ["ai-backend"]
    assert hardening["networks"]["ai-backend"]["driver"] == "bridge"
    assert "ai-backend" in hardening["services"]["control-center"]["networks"]
