from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_compose_enforces_nats_auth_in_base_and_hardening_overlay_only_adds_network_isolation():
    base = yaml.safe_load((ROOT / "compose.yaml").read_text())
    hardening = yaml.safe_load((ROOT / "compose.hardening.yaml").read_text())
    assert "redis" not in base["services"]
    assert "ports" not in base["services"]["ollama"]
    assert base["services"]["ollama"]["image"] != "ollama/ollama:latest"

    # NATS must never start without token authentication, including when an
    # operator uses docker compose directly instead of the optional overlay.
    command = base["services"]["nats"]["command"]
    assert "--auth" in command
    assert "--http_port=8222" in command
    assert command[-1] == "${NATS_TOKEN:?set NATS_TOKEN in .env}"
    assert base["services"]["control-center"]["environment"]["AETHER_NATS_TOKEN"] == "${NATS_TOKEN:-}"
    for service in ("agent-orchestrator", "cpu-worker"):
        assert base["services"][service]["environment"]["NATS_TOKEN"] == "${NATS_TOKEN:?set NATS_TOKEN in .env}"

    # The overlay must not duplicate auth settings or silently replace them.
    assert "nats" not in hardening["services"]
    assert "NATS_TOKEN" not in hardening["services"]["control-center"].get("environment", {})
    for service in ("agent-orchestrator", "cpu-worker"):
        assert "NATS_TOKEN" not in hardening["services"][service].get("environment", {})
    assert hardening["services"]["ollama"]["networks"] == ["ai-backend"]
    assert hardening["networks"]["ai-backend"]["driver"] == "bridge"
    assert "ai-backend" in hardening["services"]["control-center"]["networks"]
