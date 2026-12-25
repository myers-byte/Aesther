"""Queue guarantees: ordering, dependencies, idempotency, fencing, recovery and backup."""

import json
import multiprocessing
import os
import signal
import socket
import sqlite3
import threading
import time

import pytest

from aether import cli, jobs
from aether.job_kinds import KINDS
from aether.jobs import JobConflict, JobNotFound, JobQueueFull, JobStore, restore_database
from aether.workers import HANDLERS, JobContext, JobRunner, JobStopped

PROBE = "host_snapshot"


@pytest.fixture
def store(tmp_path):
    return JobStore(tmp_path / "jobs.sqlite3")


def finish(store, result=None):
    job = store.claim()
    assert store.complete(job["id"], job["lease_token"], result or {})
    return job["id"]


def status(store, job_id):
    return store.get(job_id)["status"]


def expire(store, job_id):
    with store.db() as connection:
        connection.execute("UPDATE jobs SET lease_expires=0 WHERE id=?", (job_id,))


def test_every_runnable_kind_has_a_handler():
    assert set(HANDLERS) == {name for name, kind in KINDS.items() if kind.runnable}


def test_priority_wins_but_waiting_prevents_starvation(store):
    old = store.submit(PROBE, priority=0)["id"]
    urgent = store.submit(PROBE, priority=5)["id"]
    assert finish(store) == urgent
    with store.db() as connection:
        connection.execute("UPDATE jobs SET created=created-600 WHERE id=?", (old,))
    store.submit(PROBE, priority=9)
    assert finish(store) == old


def test_delayed_jobs_wait(store):
    job = store.submit(PROBE, delay_s=60)["id"]
    assert store.claim() is None
    with store.db() as connection:
        connection.execute("UPDATE jobs SET available_at=0 WHERE id=?", (job,))
    assert store.claim()["id"] == job


def test_deadline_fails_a_job_that_never_ran(store):
    job = store.submit(PROBE, deadline_s=1, delay_s=60)["id"]
    with store.db() as connection:
        connection.execute("UPDATE jobs SET deadline=1 WHERE id=?", (job,))
    assert store.claim() is None
    assert store.get(job)["error"] == "deadline passed before the job ran"


def test_idempotency_key_returns_the_first_job(store):
    first = store.submit("workspace_read", {"path": "a"}, idempotency_key="k")
    again = store.submit("workspace_read", {"path": "a"}, idempotency_key="k")
    assert again["id"] == first["id"] and again["duplicate"]
    with pytest.raises(JobConflict):
        store.submit("workspace_read", {"path": "b"}, idempotency_key="k")
    # Keys belong to whoever used them, so an agent cannot probe the operator's.
    assert store.submit("workspace_read", {"path": "b"}, idempotency_key="k", actor="agent")["id"] != first["id"]


def test_workflow_runs_in_dependency_order(store):
    ids = store.submit_workflow(
        {
            "last": {"kind": PROBE, "after": ["left", "right"]},
            "left": {"kind": PROBE, "after": ["first"]},
            "right": {"kind": PROBE, "after": ["first"]},
            "first": {"kind": PROBE},
        }
    )["jobs"]
    assert finish(store) == ids["first"]
    assert {finish(store), finish(store)} == {ids["left"], ids["right"]}
    assert finish(store) == ids["last"]


def test_failure_cancels_everything_downstream(store):
    ids = store.submit_workflow(
        {"a": {"kind": PROBE}, "b": {"kind": PROBE, "after": ["a"]}, "c": {"kind": PROBE, "after": ["b"]}}
    )["jobs"]
    job = store.claim()
    store.fail(job["id"], job["lease_token"], "broken", permanent=True)
    assert [status(store, ids[name]) for name in "abc"] == ["failed", "cancelled", "cancelled"]
    with pytest.raises(JobConflict, match="retry it first"):
        store.retry(ids["c"])
    store.retry(ids["a"])
    finish(store)
    assert store.retry(ids["b"])["status"] == "queued"


@pytest.mark.parametrize(
    ("graph", "message"),
    [
        ({}, "1 to 64"),
        ({"a": {"kind": PROBE, "after": ["b"]}, "b": {"kind": PROBE, "after": ["a"]}}, "cycle"),
        ({"a": {"kind": PROBE, "after": ["missing"]}}, "must list jobs"),
        ({"a": {"kind": PROBE, "actor": "operator"}}, "accepts only"),
        ({"a": {"kind": PROBE}, "b": {"kind": "shell"}}, "allowlisted"),
    ],
)
def test_bad_workflows_store_nothing(store, graph, message):
    with pytest.raises(ValueError, match=message):
        store.submit_workflow(graph)
    assert store.list() == []


@pytest.mark.parametrize(
    ("kind", "payload", "options"),
    [
        (PROBE, {"extra": 1}, {}),
        ("workspace_read", {}, {}),
        ("workspace_read", {"path": 3}, {}),
        ("branch_command", {"checkpoint": "c", "command": "ls"}, {}),
        ("workspace_write", {"path": "a", "content": "x" * 17000}, {}),
        (PROBE, [], {}),
        (PROBE, {}, {"priority": 11}),
        (PROBE, {}, {"priority": True}),
        (PROBE, {}, {"delay_s": -1}),
        (PROBE, {}, {"delay_s": float("nan")}),
        (PROBE, {}, {"max_attempts": 0}),
        (PROBE, {}, {"idempotency_key": ""}),
        (PROBE, {}, {"after": "abc"}),
    ],
)
def test_invalid_submissions_are_refused(store, kind, payload, options):
    with pytest.raises(ValueError):
        store.submit(kind, payload, **options)
    assert store.list() == []


def test_agent_privileged_jobs_wait_for_the_operator(store, monkeypatch):
    payload = {"vm": "default", "name": "c1"}
    assert store.submit("vm_checkpoint", payload)["status"] == "queued"
    waiting = store.submit("vm_checkpoint", payload, actor="agent")
    assert waiting["status"] == "awaiting_operator"
    assert store.approve(waiting["id"])["status"] == "queued"
    with pytest.raises(JobConflict):
        store.approve(waiting["id"])
    with pytest.raises(JobConflict, match="on the host"):
        store.approve(store.submit("os_build_request")["id"])
    monkeypatch.setattr(jobs, "MAX_AGENT_JOBS", 1)
    with pytest.raises(JobQueueFull, match="agent"):
        store.submit(PROBE, actor="agent")
    store.submit(PROBE)


def test_approval_still_applies_after_dependencies_finish(store):
    first = store.submit(PROBE, actor="agent")["id"]
    second = store.submit("vm_checkpoint", {"vm": "default", "name": "c"}, after=[first], actor="agent")["id"]
    assert status(store, second) == "blocked"
    finish(store)
    assert status(store, second) == "awaiting_operator"


def test_cancel_and_missing_jobs(store):
    job = store.submit(PROBE)["id"]
    assert store.cancel(job)["status"] == "cancelled"
    with pytest.raises(JobConflict):
        store.cancel(job)
    for call in (store.cancel, store.approve, store.retry, store.get):
        with pytest.raises(JobNotFound):
            call("0" * 32)


def test_cancelled_job_whose_worker_died_is_not_run_again(store):
    job = store.submit(PROBE)["id"]
    store.claim()
    assert store.cancel(job)["cancel_requested"]
    expire(store, job)
    assert store.claim() is None
    assert status(store, job) == "cancelled"


def test_stale_worker_cannot_renew_save_or_release(store):
    job = store.submit(PROBE)["id"]
    stale = store.claim()
    assert store.renew(job, stale["lease_token"])
    assert store.save_progress(job, stale["lease_token"], {"step": 1})
    expire(store, job)
    fresh = store.claim()
    assert fresh["progress"] == {"step": 1} and fresh["attempt"] == 2
    assert not store.renew(job, stale["lease_token"])
    assert not store.save_progress(job, stale["lease_token"], {"step": 9})
    assert not store.release(job, stale["lease_token"])


def test_private_payloads_are_hidden_from_the_list(store):
    job = store.submit("workspace_write", {"path": "a", "content": "secret"})["id"]
    assert "secret" not in json.dumps(store.list())
    assert store.get(job)["payload"]["content"] == "secret"


def test_retention_keeps_jobs_that_others_wait_for(store, monkeypatch):
    monkeypatch.setattr(jobs, "MAX_TERMINAL_JOBS", 1)
    first = store.submit(PROBE, priority=10)["id"]
    slow = store.submit(PROBE, delay_s=60)["id"]
    store.submit(PROBE, after=[first, slow])
    finish(store)
    for _ in range(3):
        store.submit(PROBE)
        finish(store)
    assert status(store, first) == "completed"


def test_an_idle_queue_is_not_written(store):
    before = store.db
    with before() as connection:
        version = connection.execute("PRAGMA data_version").fetchone()[0]
        for _ in range(5):
            assert store.claim() is None
        assert connection.execute("PRAGMA data_version").fetchone()[0] == version


# --- several processes ------------------------------------------------------


def _drain(path, output):
    store, seen = JobStore(path), []
    while job := store.claim(str(os.getpid())):
        seen.append(job["id"])
        store.complete(job["id"], job["lease_token"], {})
    output.put(seen)


def test_competing_processes_never_share_a_job(store):
    expected = {store.submit(PROBE)["id"] for _ in range(60)}
    context = multiprocessing.get_context("spawn")
    output = context.Queue()
    workers = [context.Process(target=_drain, args=(store.path, output)) for _ in range(4)]
    for worker in workers:
        worker.start()
    seen = [job for _ in workers for job in output.get(timeout=60)]
    for worker in workers:
        worker.join(timeout=10)
    assert len(seen) == len(expected) and set(seen) == expected
    assert store.stats()["counts"] == {"completed": 60}


def _claim_and_hang(path, ready):
    JobStore(path).claim("doomed")
    ready.set()
    time.sleep(60)


def test_job_survives_a_killed_worker(store):
    job = store.submit(PROBE)["id"]
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    worker = context.Process(target=_claim_and_hang, args=(store.path, ready))
    worker.start()
    assert ready.wait(30)
    os.kill(worker.pid, signal.SIGKILL)
    worker.join(timeout=10)
    assert store.claim() is None  # still leased
    expire(store, job)
    assert JobRunner(store).run_once()
    detail = store.get(job)
    assert (detail["status"], detail["attempts"]) == ("completed", 2)
    assert [event["event"] for event in detail["history"]] == [
        "submitted",
        "started",
        "recovered",
        "started",
        "completed",
    ]


# --- worker behaviour -------------------------------------------------------


@pytest.fixture
def patient(store, monkeypatch):
    """A runner whose host_snapshot job loops until it is told to stop."""
    monkeypatch.setattr(JobContext, "POLL_SECONDS", 0.02)
    started = threading.Event()

    def handler(context, payload):
        started.set()
        for _ in range(1000):
            context.check()
            time.sleep(0.01)
        raise AssertionError("was never stopped")

    monkeypatch.setitem(HANDLERS, PROBE, handler)
    runner = JobRunner(store, poll_seconds=0.1)
    yield runner, started
    runner.stop(timeout=5)


def wait_for(store, job, expected):
    deadline = time.monotonic() + 5
    while status(store, job) != expected and time.monotonic() < deadline:
        time.sleep(0.02)
    return store.get(job)


def test_running_job_can_be_cancelled(store, patient):
    runner, started = patient
    job = store.submit(PROBE)["id"]
    runner.start()
    assert started.wait(5)
    [worker] = store.list_workers()
    assert worker["healthy"]
    store.cancel(job)
    assert wait_for(store, job, "cancelled")["error"] == "cancelled by request"


def test_running_job_stops_at_its_deadline(store, patient):
    runner, _ = patient
    job = store.submit(PROBE, deadline_s=1)["id"]
    runner.start()
    assert wait_for(store, job, "failed")["error"] == "deadline passed while running"


def test_shutdown_returns_the_job_without_using_an_attempt(store, patient):
    runner, started = patient
    job = store.submit(PROBE)["id"]
    runner.start()
    assert started.wait(5)
    runner.stop(timeout=5)
    detail = store.get(job)
    assert (detail["status"], detail["attempts"]) == ("queued", 0)
    assert store.list_workers() == []


def test_long_job_keeps_its_lease(store, monkeypatch):
    monkeypatch.setattr(JobContext, "POLL_SECONDS", 0.02)
    monkeypatch.setattr(jobs, "JOB_LEASE_SECONDS", 2)  # a busy test machine can stand still for a second
    monkeypatch.setitem(HANDLERS, PROBE, lambda context, payload: time.sleep(5) or {"ok": True})
    job = store.submit(PROBE)["id"]
    JobRunner(store).run_once()
    assert (store.get(job)["status"], store.get(job)["attempts"]) == ("completed", 1)


def test_lost_lease_stops_the_handler_without_recording_anything(store, patient):
    runner, _ = patient
    job = store.submit(PROBE)["id"]
    claimed = store.claim()
    expire(store, job)
    with JobContext(runner, claimed, "w") as context, pytest.raises(JobStopped) as stopped:
        context.stop_reason = "lost"
        context.check()
    assert stopped.value.reason == "lost" and status(store, job) == "running"


def test_worker_survives_a_database_error(store, monkeypatch):
    runner, calls = JobRunner(store, poll_seconds=0.1), []

    def claim(*_):
        calls.append(1)
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(store, "claim", claim)
    runner.start()
    time.sleep(0.4)
    assert len(calls) > 1 and runner.threads[0].is_alive()
    runner.stop()


# --- schema, backup and restore ---------------------------------------------


def test_upgrade_keeps_a_copy_of_the_old_database(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY, kind TEXT, status TEXT, created REAL)")
        connection.execute("INSERT INTO jobs VALUES('j1','host_snapshot','queued',1.0)")
    store = JobStore(path)
    assert store.claim()["id"] == "j1"
    with sqlite3.connect(f"{path}.v0.bak") as connection:
        assert connection.execute("SELECT status FROM jobs").fetchone() == ("queued",)
    JobStore(path)  # opening again does not migrate again
    assert len(list(tmp_path.glob("*.bak"))) == 1


def test_a_newer_database_is_left_alone(tmp_path):
    path = tmp_path / "new.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version=99")
    with pytest.raises(RuntimeError, match="newer"):
        JobStore(path)


def test_backup_restore_and_rotation(store, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "MAX_BACKUPS", 2)
    kept = store.submit(PROBE)["id"]
    backup = store.backup()["file"]
    lost = store.submit(PROBE)["id"]
    previous = restore_database(backup, store.path)
    assert status(store, kept) == "queued"
    with pytest.raises(JobNotFound):
        store.get(lost)
    assert JobStore(previous).get(lost)["status"] == "queued"
    for _ in range(3):
        time.sleep(0.002)
        store.backup()
    assert len(list((tmp_path / "backups").iterdir())) == 2


def test_restore_refuses_damaged_files(store, tmp_path):
    bad = tmp_path / "bad.sqlite3"
    bad.write_bytes(b"not a database" * 100)
    job = store.submit(PROBE)["id"]
    with pytest.raises(ValueError, match="not a usable"):
        restore_database(bad, store.path)
    assert status(store, job) == "queued"


def test_cli_restore_refuses_while_the_service_is_active(store, monkeypatch, capsys):
    monkeypatch.setattr(cli, "DB_PATH", type(cli.DB_PATH)(store.path))
    assert cli.main(["backup"]) == 0
    backup = capsys.readouterr().out.strip()
    host = socket.gethostname()
    store.heartbeat(f"{host}:999999999:crashed", "1")
    store.heartbeat(f"{host}:{os.getpid()}:live", "1")
    assert cli.main(["restore", backup]) == 1
    assert "stop it first" in capsys.readouterr().err
    store.deregister(f"{host}:{os.getpid()}:live")
    assert cli.main(["restore", backup]) == 0
