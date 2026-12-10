import pytest
from aether.jobs import JobStore
def test_job_persists(tmp_path):
 s=JobStore(str(tmp_path/'jobs.db')); j=s.submit('host_snapshot'); assert s.list()[0]['id']==j['id']
def test_unlisted_job_rejected(tmp_path):
 s=JobStore(str(tmp_path/'jobs.db'))
 with pytest.raises(ValueError): s.submit('arbitrary_shell')


def test_active_job_queue_is_bounded(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_ACTIVE_JOBS", 1)
    store = JobStore(str(tmp_path / "jobs.db"))
    store.submit("host_snapshot")
    with pytest.raises(jobs.JobQueueFull):
        store.submit("vm_preflight")


def test_audit_retention_is_bounded(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_AUDIT_EVENTS", 3)
    store = JobStore(str(tmp_path / "jobs.db"))
    for index in range(5):
        store.audit("test", "event", str(index))
    events = store.list_audit(500)
    assert len(events) == 3
    assert [event["subject"] for event in events] == ["4", "3", "2"]


def test_terminal_job_retention_is_bounded(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_TERMINAL_JOBS", 2)
    store = JobStore(str(tmp_path / "jobs.db"))
    for index in range(4):
        store.submit("host_snapshot")
        claimed = store.claim()
        store.complete(claimed["id"], {"sequence": index})
    assert len(store.list()) == 2
    assert all(item["status"] == "completed" for item in store.list())


def test_sqlite_uses_wal_mode(tmp_path):
    store = JobStore(str(tmp_path / "jobs.db"))
    with store.db() as connection:
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"
