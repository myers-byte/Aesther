from aether.jobs import JobStore
from aether.workers import JobRunner
from aether.architecture import registry


def test_gaming_preflight_is_read_only(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    job = store.submit("gaming_preflight")
    assert JobRunner(store).run_once() is True
    result = next(x for x in store.list() if x["id"] == job["id"])
    assert result["status"] == "completed"
    assert result["result"]["execution"] == "read_only_preflight_no_settings_changed"
    assert "vulkaninfo" in result["result"]["tools"]


def test_meta_observation_does_not_mutate_host(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    job = store.submit("meta_observe")
    assert JobRunner(store).run_once() is True
    result = next(x for x in store.list() if x["id"] == job["id"])
    assert result["status"] == "completed"
    assert result["result"]["mode"] == "observe_only_no_adaptive_changes"
    assert result["result"]["architecture_registry"]["core_planes"] == len(registry()["planes"])
