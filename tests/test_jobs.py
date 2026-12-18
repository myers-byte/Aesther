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
        store.complete(claimed["id"], claimed["lease_token"], {"sequence": index})
    assert len(store.list()) == 2
    assert all(item["status"] == "completed" for item in store.list())


def test_sqlite_uses_wal_mode(tmp_path):
    store = JobStore(str(tmp_path / "jobs.db"))
    with store.db() as connection:
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_failed_jobs_retry_with_bounded_attempts(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_JOB_ATTEMPTS", 2)
    monkeypatch.setattr(jobs, "RETRY_BASE_SECONDS", 0)
    store = JobStore(str(tmp_path / "jobs.db"))
    submitted = store.submit("host_snapshot")

    first = store.claim()
    assert first["id"] == submitted["id"]
    assert store.fail(first["id"], first["lease_token"], "transient failure") is True
    assert store.list()[0]["status"] == "queued"

    second = store.claim()
    assert second["id"] == submitted["id"]
    assert store.fail(second["id"], second["lease_token"], "permanent failure") is False
    item = store.list()[0]
    assert item["status"] == "failed"
    assert item["attempts"] == 2
    assert item["error"] == "permanent failure"


def test_expired_worker_lease_is_recovered(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "JOB_LEASE_SECONDS", 5)
    monkeypatch.setattr(jobs, "MAX_JOB_ATTEMPTS", 3)
    store = JobStore(str(tmp_path / "jobs.db"))
    submitted = store.submit("host_snapshot")
    first = store.claim()
    assert first["id"] == submitted["id"]

    with store.db() as connection:
        connection.execute(
            "UPDATE jobs SET lease_expires=? WHERE id=?",
            (0, submitted["id"]),
        )

    recovered = store.claim()
    assert recovered["id"] == submitted["id"]
    item = store.list()[0]
    assert item["status"] == "running"
    assert item["attempts"] == 2
    assert item["error"] == "worker lease expired; job recovered"


def test_expired_lease_exhausts_attempt_budget(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_JOB_ATTEMPTS", 1)
    store = JobStore(str(tmp_path / "jobs.db"))
    submitted = store.submit("host_snapshot")
    store.claim()
    with store.db() as connection:
        connection.execute(
            "UPDATE jobs SET lease_expires=? WHERE id=?",
            (0, submitted["id"]),
        )
    assert store.claim() is None
    item = store.list()[0]
    assert item["status"] == "failed"
    assert item["attempts"] == 1


def test_schema_migration_recovers_legacy_running_job(tmp_path, monkeypatch):
    import sqlite3
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_JOB_ATTEMPTS", 3)
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE jobs(
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
            created REAL NOT NULL, started REAL, finished REAL,
            attempts INTEGER NOT NULL DEFAULT 0, result TEXT, error TEXT
        )""")
        connection.execute(
            "INSERT INTO jobs(id,kind,status,created,attempts) VALUES(?,?,?,?,?)",
            ("legacy-job", "host_snapshot", "running", 1.0, 1),
        )
    store = JobStore(str(path))
    claimed = store.claim()
    assert claimed["id"] == "legacy-job"
    assert claimed["kind"] == "host_snapshot"
    assert claimed["lease_token"]
    item = store.list()[0]
    assert item["attempts"] == 2
    assert item["status"] == "running"


def test_stale_worker_cannot_complete_or_fail_reclaimed_job(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "JOB_LEASE_SECONDS", 5)
    monkeypatch.setattr(jobs, "MAX_JOB_ATTEMPTS", 3)
    store = JobStore(str(tmp_path / "jobs.db"))
    submitted = store.submit("host_snapshot")
    first = store.claim()
    with store.db() as connection:
        connection.execute(
            "UPDATE jobs SET lease_expires=0 WHERE id=?", (submitted["id"],)
        )
    second = store.claim()
    assert second["lease_token"] != first["lease_token"]

    assert store.complete(first["id"], first["lease_token"], {"stale": True}) is False
    assert store.fail(first["id"], first["lease_token"], "late failure") is False
    assert store.complete(second["id"], second["lease_token"], {"fresh": True}) is True
    item = store.list()[0]
    assert item["status"] == "completed"
    assert item["result"] == {"fresh": True}


def test_job_listing_never_exposes_worker_lease_token(tmp_path):
    store = JobStore(str(tmp_path / "jobs.db"))
    submitted = store.submit("host_snapshot")
    claimed = store.claim()
    assert claimed["id"] == submitted["id"]
    assert "lease_token" not in store.list()[0]


def test_expired_lease_cannot_commit_before_reclaim(tmp_path):
    store = JobStore(str(tmp_path / "jobs.db"))
    submitted = store.submit("host_snapshot")
    claimed = store.claim()
    with store.db() as connection:
        connection.execute(
            "UPDATE jobs SET lease_expires=0 WHERE id=?", (submitted["id"],)
        )
    assert store.complete(claimed["id"], claimed["lease_token"], {"late": True}) is False
    assert store.fail(claimed["id"], claimed["lease_token"], "late failure") is False
    assert store.list()[0]["status"] == "running"


def test_expired_lease_exhaustion_obeys_terminal_retention(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_JOB_ATTEMPTS", 1)
    monkeypatch.setattr(jobs, "MAX_TERMINAL_JOBS", 1)
    store = JobStore(str(tmp_path / "jobs.db"))
    for index in range(3):
        submitted = store.submit("host_snapshot")
        store.claim()
        with store.db() as connection:
            connection.execute(
                "UPDATE jobs SET lease_expires=0 WHERE id=?", (submitted["id"],)
            )
        assert store.claim() is None
    assert len(store.list()) == 1
    assert store.list()[0]["status"] == "failed"


def test_expired_lease_cannot_commit_before_reclaim(tmp_path):
    store = JobStore(str(tmp_path / "jobs.db"))
    submitted = store.submit("host_snapshot")
    claimed = store.claim()
    with store.db() as connection:
        connection.execute(
            "UPDATE jobs SET lease_expires=0 WHERE id=?", (submitted["id"],)
        )
    assert store.complete(claimed["id"], claimed["lease_token"], {"late": True}) is False
    assert store.fail(claimed["id"], claimed["lease_token"], "late failure") is False
    assert store.list()[0]["status"] == "running"


def test_expired_lease_exhaustion_obeys_terminal_retention(tmp_path, monkeypatch):
    import aether.jobs as jobs
    monkeypatch.setattr(jobs, "MAX_JOB_ATTEMPTS", 1)
    monkeypatch.setattr(jobs, "MAX_TERMINAL_JOBS", 1)
    store = JobStore(str(tmp_path / "jobs.db"))
    for _ in range(3):
        submitted = store.submit("host_snapshot")
        store.claim()
        with store.db() as connection:
            connection.execute(
                "UPDATE jobs SET lease_expires=0 WHERE id=?", (submitted["id"],)
            )
        assert store.claim() is None
    assert len(store.list()) == 1
    assert store.list()[0]["status"] == "failed"
