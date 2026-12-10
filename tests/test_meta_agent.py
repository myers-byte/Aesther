import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "meta-agent.py"
SPEC = importlib.util.spec_from_file_location("aether_meta_agent", MODULE)
META = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(META)


def test_cycle_is_observe_only_and_never_actuates():
    result = META.cycle({"memory_pressure_threshold": 0.90, "allowed_actions": []})
    assert result["actuation"] == "disabled"
    assert result["decision"] in {"observe_only", "no_change"}
    assert "observed" in result and "digital_twin" in result and "canary" in result


def test_high_memory_pressure_requires_approval():
    proposal = META.analyse({"memory_used_ratio": 0.95}, {"memory_pressure_threshold": 0.90})
    assert proposal["action"] == "recommend_reduce_batch_concurrency"
    assert proposal["requires_human_approval"] is True
