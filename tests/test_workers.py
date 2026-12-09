from aether.jobs import JobStore
from aether.workers import JobRunner


def test_read_only_job_is_claimed_and_completed(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    submitted = store.submit("capacity_estimate")
    assert JobRunner(store).run_once() is True
    job = next(item for item in store.list() if item["id"] == submitted["id"])
    assert job["status"] == "completed"
    assert job["result"]["enforcement"] == "not_configured_read_only"
    assert job["attempts"] == 1


def test_build_request_waits_for_operator(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    submitted = store.submit("os_build_request")
    assert JobRunner(store).run_once() is False
    job = next(item for item in store.list() if item["id"] == submitted["id"])
    assert job["status"] == "awaiting_operator"


def test_worker_rejects_arbitrary_job_kind(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    try:
        store.submit("arbitrary_shell")
    except ValueError:
        pass
    else:
        raise AssertionError("unallowlisted job kind accepted")
