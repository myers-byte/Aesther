from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_compose_enforces_nats_auth_in_base_and_hardening_overlay_only_adds_network_isolation():
    base = yaml.safe_load((ROOT / "compose.yaml").read_text())
    hardening = yaml.safe_load((ROOT / "compose.hardening.yaml").read_text())
    assert "redis" not in base["services"]
    assert "ports" not in base["services"]["ollama"]
    assert base["services"]["ollama"]["image"] != "ollama/ollama:latest"

    # NATS must fail closed at container start even when the optional overlay
    # is omitted. The $$ escape defers token expansion to the container shell,
    # so unrelated Compose profiles can still be rendered without a token.
    nats = base["services"]["nats"]
    assert nats["entrypoint"] == ["/bin/sh", "-ec"]
    command = nats["command"][0]
    assert 'test -n "$$NATS_TOKEN"' in command
    assert '--auth "$$NATS_TOKEN"' in command
    assert nats["environment"]["NATS_TOKEN"] == "${NATS_TOKEN:-}"
    assert base["services"]["control-center"]["environment"]["AETHER_NATS_TOKEN"] == "${NATS_TOKEN:-}"
    for service in ("agent-orchestrator", "cpu-worker"):
        assert base["services"][service]["environment"]["NATS_TOKEN"] == "${NATS_TOKEN:-}"

    # The overlay must not duplicate auth settings or silently replace them.
    assert "nats" not in hardening["services"]
    assert "NATS_TOKEN" not in hardening["services"]["control-center"].get("environment", {})
    for service in ("agent-orchestrator", "cpu-worker"):
        assert "NATS_TOKEN" not in hardening["services"].get(service, {}).get("environment", {})
    assert hardening["services"]["ollama"]["networks"] == ["ai-backend"]
    assert hardening["networks"]["ai-backend"]["driver"] == "bridge"
    assert "ai-backend" in hardening["services"]["control-center"]["networks"]
