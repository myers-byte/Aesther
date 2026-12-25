"""Durable SQLite job queue.

Delivery is at least once. A worker holds a job through an expiring lease whose random
token fences every later write, so a worker that lost its lease cannot record a result.
A job can still run again after a crash, so handlers must be safe to repeat.

States: ``blocked`` (waiting for other jobs), ``awaiting_operator``, ``queued``,
``running``, and the final ``completed``, ``failed`` and ``cancelled``. Failed jobs are
the dead letters: they keep their error and history and can be retried.
"""

import json
import os
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from .access import named
from .job_kinds import APPROVAL_LEVEL, KINDS, validate

SCHEMA_VERSION = 2
RUNNABLE = tuple(sorted(name for name, kind in KINDS.items() if kind.runnable))
MAX_PRIORITY = 10
MAX_DELAY_SECONDS = 366 * 86400
MAX_DEPENDENCIES = 32
MAX_BACKUPS = 10
WORKER_STALE_SECONDS = 60


def _bounded_limit(name, default, minimum, maximum):
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


MAX_ACTIVE_JOBS = _bounded_limit("AETHER_MAX_ACTIVE_JOBS", 1000, 1, 10000)
MAX_AGENT_JOBS = _bounded_limit("AETHER_MAX_AGENT_JOBS", 100, 1, 10000)
MAX_AUDIT_EVENTS = _bounded_limit("AETHER_MAX_AUDIT_EVENTS", 10000, 100, 100000)
MAX_TERMINAL_JOBS = _bounded_limit("AETHER_MAX_TERMINAL_JOBS", 5000, 100, 100000)
MAX_JOB_ATTEMPTS = _bounded_limit("AETHER_MAX_JOB_ATTEMPTS", 3, 1, 10)
JOB_LEASE_SECONDS = _bounded_limit("AETHER_JOB_LEASE_SECONDS", 120, 5, 3600)
RETRY_BASE_SECONDS = _bounded_limit("AETHER_RETRY_BASE_SECONDS", 2, 0, 300)

# Columns added since the first release. Older code ignores them, so a rollback still opens the file.
COLUMNS = {
    "started": "REAL",
    "finished": "REAL",
    "attempts": "INTEGER NOT NULL DEFAULT 0",
    "result": "TEXT",
    "error": "TEXT",
    "available_at": "REAL",
    "lease_expires": "REAL",
    "lease_token": "TEXT",
    "payload": "TEXT NOT NULL DEFAULT '{}'",
    "priority": "INTEGER NOT NULL DEFAULT 0",
    "deadline": "REAL",
    "max_attempts": "INTEGER",
    "idempotency_key": "TEXT",
    "actor": "TEXT NOT NULL DEFAULT 'service'",
    "worker": "TEXT",
    "progress": "TEXT",
    "workflow": "TEXT",
    "needs_approval": "INTEGER NOT NULL DEFAULT 0",
    "cancel_requested": "INTEGER NOT NULL DEFAULT 0",
}


class JobQueueFull(RuntimeError):
    """Raised when the bounded operator job queue has no capacity."""


class JobNotFound(ValueError):
    status = 404


class JobConflict(ValueError):
    """The job's present state does not allow the request."""

    status = 409


def check_database(path, table="jobs"):
    """Raise ``ValueError`` unless ``path`` is an intact database holding ``table``."""
    try:
        connection = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
        try:
            verdict = connection.execute("PRAGMA integrity_check").fetchone()[0]
            connection.execute(f"SELECT * FROM {table} LIMIT 1").fetchall()
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise ValueError(f"{path} is not a usable database: {error}") from None
    if verdict != "ok":
        raise ValueError(f"{path} failed its integrity check: {verdict}")


def _copy_database(source, target, table="jobs"):
    """Make a consistent copy of a live database, verify it, then move it into place."""
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    origin, copy = sqlite3.connect(source), sqlite3.connect(partial)
    try:
        origin.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")
    finally:
        copy.close()
        origin.close()
    partial.chmod(0o600)
    check_database(partial, table)
    os.replace(partial, target)


def restore_database(backup, path, table="jobs"):
    """Replace a stopped service's database, keeping the one it replaces."""
    backup, path = Path(backup), Path(path)
    check_database(backup, table)
    staged = path.with_name(path.name + ".restoring")
    _copy_database(backup, staged, table)
    previous = None
    if path.exists():
        previous = path.with_name(f"{path.name}.replaced-{time.time_ns() // 1_000_000}")
        # As it is, with its unwritten changes: it may be damaged, which is why someone is restoring.
        for suffix in ("", "-wal", "-shm"):
            if (part := path.with_name(path.name + suffix)).exists():
                shutil.copy2(part, previous.with_name(previous.name + suffix))
    for suffix in ("-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    os.replace(staged, path)
    return previous


class JobStore:
    def __init__(self, path, ledger=None):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path, self.ledger = str(path), ledger
        self._migrate()

    def _migrate(self):
        with self.db() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            columns = {row[1] for row in connection.execute("PRAGMA table_info(jobs)")}
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"{self.path} was written by a newer AETHER release (schema {version})")
        if columns and version < SCHEMA_VERSION:
            _copy_database(self.path, Path(f"{self.path}.v{version}.bak"))
        with self.db() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                created REAL NOT NULL
            )""")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(jobs)")}
            for name, sql_type in COLUMNS.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")
            # Jobs created by older versions have no lease timestamp. Treat
            # those orphaned running rows as expired during the first upgrade.
            connection.execute("UPDATE jobs SET lease_expires=0 WHERE status='running' AND lease_expires IS NULL")
            for statement in (
                """CREATE TABLE IF NOT EXISTS audit_events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL,
                    actor TEXT NOT NULL, event TEXT NOT NULL, subject TEXT NOT NULL,
                    details TEXT NOT NULL)""",
                """CREATE TABLE IF NOT EXISTS job_dependencies(
                    job_id TEXT NOT NULL, depends_on TEXT NOT NULL, PRIMARY KEY(job_id,depends_on))""",
                "CREATE INDEX IF NOT EXISTS job_dependents ON job_dependencies(depends_on)",
                """CREATE TABLE IF NOT EXISTS job_events(
                    id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, at REAL NOT NULL,
                    event TEXT NOT NULL, detail TEXT)""",
                "CREATE INDEX IF NOT EXISTS job_history ON job_events(job_id)",
                "CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs(status,created)",
                """CREATE UNIQUE INDEX IF NOT EXISTS jobs_by_key ON jobs(actor,idempotency_key)
                    WHERE idempotency_key IS NOT NULL""",
                """CREATE TABLE IF NOT EXISTS workers(
                    id TEXT PRIMARY KEY, version TEXT NOT NULL, kinds TEXT NOT NULL,
                    started REAL NOT NULL, heartbeat REAL NOT NULL, job_id TEXT)""",
            ):
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @contextmanager
    def db(self):
        """Yield a connection that commits on success, rolls back on error and always closes."""
        connection = sqlite3.connect(self.path, timeout=10)
        connection.execute("PRAGMA busy_timeout=10000")
        connection.execute("PRAGMA synchronous=FULL")  # an accepted job must survive power loss
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    # --- audit --------------------------------------------------------------

    def audit(self, actor, event, subject, details=None):
        """Record what happened: permanently in the ledger, and in the short feed the dashboard shows."""
        actor = named(actor)
        # Requests nobody signed in for stay out, or a stranger could fill the disk with them.
        if self.ledger is not None and actor not in ("anonymous", "local_ui"):
            self.ledger.append(actor, event, subject, details)
        with self.db() as connection:
            connection.execute(
                "INSERT INTO audit_events(created,actor,event,subject,details) VALUES(?,?,?,?,?)",
                (time.time(), str(actor), str(event), str(subject), json.dumps(details or {}, sort_keys=True)),
            )
            connection.execute(
                "DELETE FROM audit_events WHERE id NOT IN (SELECT id FROM audit_events ORDER BY id DESC LIMIT ?)",
                (MAX_AUDIT_EVENTS,),
            )

    def list_audit(self, limit=100):
        with self.db() as connection:
            rows = connection.execute(
                "SELECT * FROM audit_events ORDER BY id DESC LIMIT ?",
                (max(1, min(int(limit), 500)),),
            ).fetchall()
        events = []
        for row in rows:
            item = dict(row)
            try:
                item["details"] = json.loads(item["details"])
            except (TypeError, json.JSONDecodeError):
                item["details"] = {}
            events.append(item)
        return events

    # --- submission ---------------------------------------------------------

    @staticmethod
    def _event(connection, job_id, event, detail=None):
        connection.execute(
            "INSERT INTO job_events(job_id,at,event,detail) VALUES(?,?,?,?)", (job_id, time.time(), event, detail)
        )

    @staticmethod
    def _number(value, name, minimum, maximum, kinds=(int,)):
        if type(value) not in kinds or not minimum <= value <= maximum:
            raise ValueError(f"{name} must be a number from {minimum} to {maximum}")
        return value

    def _insert(
        self,
        connection,
        kind,
        payload=None,
        *,
        priority=0,
        delay_s=0,
        deadline_s=None,
        max_attempts=None,
        after=(),
        idempotency_key=None,
        actor="service",
        workflow=None,
    ):
        text = validate(kind, {} if payload is None else payload)
        self._number(priority, "priority", -MAX_PRIORITY, MAX_PRIORITY)
        self._number(delay_s, "delay_s", 0, MAX_DELAY_SECONDS, (int, float))
        if deadline_s is not None:
            self._number(deadline_s, "deadline_s", 1, MAX_DELAY_SECONDS, (int, float))
        attempts = MAX_JOB_ATTEMPTS if max_attempts is None else self._number(max_attempts, "max_attempts", 1, 10)
        if idempotency_key is not None:
            if not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 128:
                raise ValueError("idempotency_key must be 1 to 128 characters")
            row = connection.execute(
                "SELECT id,kind,status,created,payload FROM jobs WHERE actor=? AND idempotency_key=?",
                (actor, idempotency_key),
            ).fetchone()
            if row:
                if (row["kind"], row["payload"]) != (kind, text):
                    raise JobConflict("idempotency_key was already used for a different job")
                return {**{key: row[key] for key in ("id", "kind", "status", "created")}, "duplicate": True}
        if not isinstance(after, (list, tuple)) or not all(isinstance(item, str) for item in after):
            raise ValueError("after must be a list of job ids")
        if len(after) > MAX_DEPENDENCIES:
            raise ValueError(f"a job can wait for at most {MAX_DEPENDENCIES} others")
        waiting = False
        for dependency in set(after):
            row = connection.execute("SELECT status FROM jobs WHERE id=?", (dependency,)).fetchone()
            if row is None:
                raise JobNotFound("dependency does not exist: " + dependency)
            if row["status"] in ("failed", "cancelled"):
                raise JobConflict(f"dependency {dependency} already {row['status']}")
            waiting |= row["status"] != "completed"
        active = "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running','awaiting_operator','blocked')"
        if connection.execute(active).fetchone()[0] >= MAX_ACTIVE_JOBS:
            raise JobQueueFull("job queue is full; retry after active work completes")
        if actor == "agent" and connection.execute(active + " AND actor='agent'").fetchone()[0] >= MAX_AGENT_JOBS:
            raise JobQueueFull("the agent has too many unfinished jobs")
        approval = not KINDS[kind].runnable or (actor == "agent" and KINDS[kind].level >= APPROVAL_LEVEL)
        status = "blocked" if waiting else "awaiting_operator" if approval else "queued"
        now, job_id = time.time(), uuid.uuid4().hex
        connection.execute(
            """INSERT INTO jobs(id,kind,status,created,payload,priority,available_at,deadline,max_attempts,
            idempotency_key,actor,workflow,needs_approval) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id,
                kind,
                status,
                now,
                text,
                priority,
                now + delay_s if delay_s else None,
                now + deadline_s if deadline_s is not None else None,
                attempts,
                idempotency_key,
                actor,
                workflow,
                int(approval),
            ),
        )
        connection.executemany(
            "INSERT INTO job_dependencies(job_id,depends_on) VALUES(?,?)", [(job_id, item) for item in set(after)]
        )
        self._event(connection, job_id, "submitted", f"by {actor}; {status}")
        return {"id": job_id, "kind": kind, "status": status, "created": now}

    def submit(self, kind, payload=None, **options):
        """Store one job. Repeating an ``idempotency_key`` returns the first job instead."""
        with self.db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            result = self._insert(connection, kind, payload, **options)
        if not result.get("duplicate"):
            details = {"job_id": result["id"], "status": result["status"]}
            self.audit(options.get("actor", "service"), "job_submitted", kind, details)
        return result

    def submit_workflow(self, jobs, actor="service"):
        """Store a graph of named jobs, all or none. ``after`` refers to names in the same graph."""
        if not isinstance(jobs, dict) or not 1 <= len(jobs) <= 64:
            raise ValueError("a workflow needs 1 to 64 named jobs")
        allowed = {"kind", "payload", "priority", "delay_s", "deadline_s", "max_attempts", "after"}
        graph = {}
        for name, spec in jobs.items():
            if not isinstance(spec, dict) or set(spec) - allowed or not isinstance(spec.get("kind"), str):
                raise ValueError(f"{name}: a job needs kind and accepts only {', '.join(sorted(allowed))}")
            after = spec.get("after", [])
            if not isinstance(after, list) or any(item not in jobs for item in after):
                raise ValueError(f"{name}: after must list jobs in this workflow")
            graph[name] = after
        try:
            order = list(TopologicalSorter(graph).static_order())
        except CycleError as error:
            raise ValueError("the workflow has a cycle: " + " → ".join(error.args[1])) from None
        workflow, ids = uuid.uuid4().hex, {}
        with self.db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for name in order:
                spec = dict(jobs[name], after=[ids[item] for item in graph[name]])
                result = self._insert(
                    connection, spec.pop("kind"), spec.pop("payload", None), **spec, actor=actor, workflow=workflow
                )
                ids[name] = result["id"]
        self.audit(actor, "workflow_submitted", workflow, {"jobs": ids})
        return {"workflow": workflow, "jobs": ids}

    # --- worker side --------------------------------------------------------

    def _settle(self, connection, job_id, status):
        """Release or cancel the jobs that were waiting for one that just finished."""
        pending = [(job_id, status)]
        while pending:
            finished, outcome = pending.pop()
            waiting = connection.execute(
                """SELECT j.id,j.needs_approval FROM job_dependencies d JOIN jobs j ON j.id=d.job_id
                WHERE d.depends_on=? AND j.status='blocked'""",
                (finished,),
            ).fetchall()
            for row in waiting:
                if outcome != "completed":
                    reason = f"dependency {finished} {outcome}"
                    connection.execute(
                        "UPDATE jobs SET status='cancelled',finished=?,error=? WHERE id=?",
                        (time.time(), reason, row["id"]),
                    )
                    self._event(connection, row["id"], "cancelled", reason)
                    pending.append((row["id"], "cancelled"))
                    continue
                unfinished = connection.execute(
                    """SELECT 1 FROM job_dependencies d JOIN jobs j ON j.id=d.depends_on
                    WHERE d.job_id=? AND j.status!='completed' LIMIT 1""",
                    (row["id"],),
                ).fetchone()
                if not unfinished:
                    ready = "awaiting_operator" if row["needs_approval"] else "queued"
                    connection.execute("UPDATE jobs SET status=? WHERE id=?", (ready, row["id"]))
                    self._event(connection, row["id"], ready, "dependencies completed")

    def _finish(self, connection, job_id, status, error=None, result=None):
        connection.execute(
            """UPDATE jobs SET status=?,finished=?,error=?,result=?,available_at=NULL,
            lease_expires=NULL,lease_token=NULL,cancel_requested=0 WHERE id=?""",
            (status, time.time(), error, result, job_id),
        )
        self._event(connection, job_id, status, error)
        self._settle(connection, job_id, status)
        self._prune_terminal_jobs(connection)

    def _recover(self, connection, now):
        """Take back work from workers that vanished, and expire work nobody started in time."""
        for row in connection.execute(
            "SELECT * FROM jobs WHERE status='running' AND lease_expires IS NOT NULL AND lease_expires<=?", (now,)
        ).fetchall():
            reason = "worker lease expired; job recovered"
            if row["cancel_requested"]:
                self._finish(connection, row["id"], "cancelled", "cancelled; its worker stopped responding")
            elif row["attempts"] >= (row["max_attempts"] or MAX_JOB_ATTEMPTS):
                self._finish(connection, row["id"], "failed", reason)
            else:
                connection.execute(
                    """UPDATE jobs SET status='queued',available_at=?,lease_expires=NULL,lease_token=NULL,error=?
                    WHERE id=?""",
                    (now, reason, row["id"]),
                )
                self._event(connection, row["id"], "recovered", reason)
        for row in connection.execute(
            "SELECT id FROM jobs WHERE status='queued' AND deadline IS NOT NULL AND deadline<=?", (now,)
        ).fetchall():
            self._finish(connection, row["id"], "failed", "deadline passed before the job ran")

    def claim(self, worker="worker", kinds=RUNNABLE):
        """Lease the next job. Waiting raises a job's rank by one priority point a minute, so none starves."""
        now = time.time()
        with self.db() as connection:
            # Polling an idle queue must not write to disk.
            due = connection.execute(
                """SELECT 1 FROM jobs WHERE (status='queued' AND (available_at IS NULL OR available_at<=?))
                OR (status='queued' AND deadline<=?)
                OR (status='running' AND lease_expires IS NOT NULL AND lease_expires<=?) LIMIT 1""",
                (now, now, now),
            ).fetchone()
            if due is None:
                return None
            connection.commit()
            connection.execute("BEGIN IMMEDIATE")
            self._recover(connection, now)
            marks = ",".join("?" * len(kinds))
            row = connection.execute(
                f"""SELECT * FROM jobs WHERE status='queued' AND (available_at IS NULL OR available_at<=?)
                AND kind IN ({marks}) ORDER BY priority+(?-created)/60.0 DESC,created,id LIMIT 1""",
                (now, *kinds, now),
            ).fetchone()
            if row is None:
                return None
            token = uuid.uuid4().hex
            connection.execute(
                """UPDATE jobs SET status='running',started=?,attempts=attempts+1,worker=?,
                lease_expires=?,lease_token=?,available_at=NULL WHERE id=?""",
                (now, worker, now + JOB_LEASE_SECONDS, token, row["id"]),
            )
            self._event(connection, row["id"], "started", f"attempt {row['attempts'] + 1} on {worker}")
            return {
                "id": row["id"],
                "kind": row["kind"],
                "payload": json.loads(row["payload"]),
                "attempt": row["attempts"] + 1,
                "deadline": row["deadline"],
                "progress": json.loads(row["progress"]) if row["progress"] else None,
                "lease_token": token,
            }

    def _held(self, connection, job_id, token):
        """Return the job only while this worker's lease on it is still valid."""
        connection.execute("BEGIN IMMEDIATE")
        return connection.execute(
            "SELECT * FROM jobs WHERE id=? AND status='running' AND lease_token=? AND lease_expires>?",
            (job_id, token, time.time()),
        ).fetchone()

    def renew(self, job_id, token):
        """Extend a lease. False means the job now belongs to someone else."""
        with self.db() as connection:
            if self._held(connection, job_id, token) is None:
                return False
            connection.execute("UPDATE jobs SET lease_expires=? WHERE id=?", (time.time() + JOB_LEASE_SECONDS, job_id))
            return True

    def cancel_requested(self, job_id):
        with self.db() as connection:
            row = connection.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
        return bool(row and row[0])

    def save_progress(self, job_id, token, progress):
        """Store a checkpoint that a later attempt receives as ``progress``."""
        with self.db() as connection:
            if self._held(connection, job_id, token) is None:
                return False
            connection.execute("UPDATE jobs SET progress=? WHERE id=?", (json.dumps(progress), job_id))
            return True

    def complete(self, job_id, lease_token, result):
        with self.db() as connection:
            if self._held(connection, job_id, lease_token) is None:
                return False
            self._finish(connection, job_id, "completed", result=json.dumps(result, sort_keys=True))
            return True

    def fail(self, job_id, lease_token, error, permanent=False, result=None):
        """Record a failure. Returns True when the job will be tried again."""
        error = str(error)[:2000]
        with self.db() as connection:
            row = self._held(connection, job_id, lease_token)
            if row is None:
                return False
            if row["cancel_requested"]:
                self._finish(connection, job_id, "cancelled", error)
                return False
            if permanent or row["attempts"] >= (row["max_attempts"] or MAX_JOB_ATTEMPTS):
                self._finish(connection, job_id, "failed", error, None if result is None else json.dumps(result))
                return False
            delay = RETRY_BASE_SECONDS * (2 ** max(0, row["attempts"] - 1))
            connection.execute(
                """UPDATE jobs SET status='queued',finished=NULL,available_at=?,lease_expires=NULL,
                lease_token=NULL,error=? WHERE id=?""",
                (time.time() + delay, error, job_id),
            )
            self._event(connection, job_id, "retry_scheduled", f"in {delay} s: {error}")
            return True

    def release(self, job_id, lease_token):
        """Hand back an unfinished job, for example during shutdown, without using up an attempt."""
        with self.db() as connection:
            if self._held(connection, job_id, lease_token) is None:
                return False
            connection.execute(
                "UPDATE jobs SET status='queued',attempts=attempts-1,lease_expires=NULL,lease_token=NULL WHERE id=?",
                (job_id,),
            )
            self._event(connection, job_id, "released", "its worker is shutting down")
            return True

    def heartbeat(self, worker, version, kinds=RUNNABLE, job_id=None):
        now = time.time()
        with self.db() as connection:
            connection.execute(
                """INSERT INTO workers(id,version,kinds,started,heartbeat,job_id) VALUES(?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat,job_id=excluded.job_id""",
                (worker, version, json.dumps(list(kinds)), now, now, job_id),
            )
            connection.execute("DELETE FROM workers WHERE heartbeat<?", (now - 86400,))

    def deregister(self, worker):
        with self.db() as connection:
            connection.execute("DELETE FROM workers WHERE id=?", (worker,))

    # --- operator side ------------------------------------------------------

    @staticmethod
    def _require(connection, job_id):
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM jobs WHERE id=?", (str(job_id),)).fetchone()
        if row is None:
            raise JobNotFound("job does not exist")
        return row

    def cancel(self, job_id, actor="service"):
        with self.db() as connection:
            row = self._require(connection, job_id)
            if row["status"] in ("completed", "failed", "cancelled"):
                raise JobConflict(f"job already {row['status']}")
            if row["status"] == "running":
                connection.execute("UPDATE jobs SET cancel_requested=1 WHERE id=?", (row["id"],))
                self._event(connection, row["id"], "cancel_requested", f"by {actor}")
                return {"id": row["id"], "status": "running", "cancel_requested": True}
            self._finish(connection, row["id"], "cancelled", f"cancelled by {actor}")
            return {"id": row["id"], "status": "cancelled"}

    def approve(self, job_id):
        with self.db() as connection:
            row = self._require(connection, job_id)
            if row["status"] != "awaiting_operator":
                raise JobConflict(f"job is {row['status']}, not awaiting approval")
            if not KINDS[row["kind"]].runnable:
                raise JobConflict(f"{row['kind']} is carried out on the host by its operator, not by a worker")
            connection.execute("UPDATE jobs SET status='queued',needs_approval=0 WHERE id=?", (row["id"],))
            self._event(connection, row["id"], "approved")
            return {"id": row["id"], "status": "queued"}

    def retry(self, job_id):
        """Queue a failed or cancelled job again with a fresh set of attempts."""
        with self.db() as connection:
            row = self._require(connection, job_id)
            if row["status"] not in ("failed", "cancelled"):
                raise JobConflict(f"job is {row['status']}, not failed or cancelled")
            blocker = connection.execute(
                """SELECT d.depends_on FROM job_dependencies d LEFT JOIN jobs j ON j.id=d.depends_on
                WHERE d.job_id=? AND (j.status IS NULL OR j.status!='completed') LIMIT 1""",
                (row["id"],),
            ).fetchone()
            if blocker:
                raise JobConflict(f"dependency {blocker[0]} has not completed; retry it first")
            status = "awaiting_operator" if row["needs_approval"] else "queued"
            connection.execute(
                """UPDATE jobs SET status=?,attempts=0,finished=NULL,error=NULL,available_at=NULL,deadline=NULL
                WHERE id=?""",
                (status, row["id"]),
            )
            self._event(connection, row["id"], "retried", "deadline cleared" if row["deadline"] else None)
            return {"id": row["id"], "status": status}

    def _prune_terminal_jobs(self, connection):
        """Keep the newest finished jobs, and any that unfinished work still depends on."""
        removed = connection.execute(
            """DELETE FROM jobs WHERE status IN ('completed','failed','cancelled') AND id NOT IN
            (SELECT id FROM jobs WHERE status IN ('completed','failed','cancelled')
            ORDER BY created DESC,id DESC LIMIT ?) AND id NOT IN
            (SELECT d.depends_on FROM job_dependencies d JOIN jobs j ON j.id=d.job_id WHERE j.status='blocked')""",
            (MAX_TERMINAL_JOBS,),
        ).rowcount
        if removed:
            connection.execute("DELETE FROM job_events WHERE job_id NOT IN (SELECT id FROM jobs)")
            connection.execute("DELETE FROM job_dependencies WHERE job_id NOT IN (SELECT id FROM jobs)")

    # --- inspection ---------------------------------------------------------

    @staticmethod
    def _public(row, full):
        item = dict(row)
        # Fencing credentials are internal worker state, never API/UI data.
        item.pop("lease_token", None)
        hidden = not full and item["kind"] in KINDS and KINDS[item["kind"]].private
        for name in ("payload", "result", "progress"):
            value = item.get(name)
            if hidden and value not in (None, "{}"):
                item[name] = "hidden; open the job with a token"
            elif value:
                try:
                    item[name] = json.loads(value)
                except json.JSONDecodeError:
                    item[name] = None
        item["level"] = KINDS[item["kind"]].level if item["kind"] in KINDS else None
        return item

    def list(self):
        with self.db() as connection:
            rows = connection.execute("SELECT * FROM jobs ORDER BY created DESC,id DESC LIMIT 100").fetchall()
        return [self._public(row, full=False) for row in rows]

    def get(self, job_id):
        with self.db() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise JobNotFound("job does not exist")
            events = connection.execute(
                "SELECT at,event,detail FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 100", (job_id,)
            ).fetchall()
            after = connection.execute("SELECT depends_on FROM job_dependencies WHERE job_id=?", (job_id,)).fetchall()
        return {
            **self._public(row, full=True),
            "after": [item[0] for item in after],
            "history": [dict(item) for item in reversed(events)],
        }

    def stats(self):
        """Queue depth by state, and how long the oldest ready job has waited."""
        now = time.time()
        with self.db() as connection:
            counts = dict(connection.execute("SELECT status,COUNT(*) FROM jobs GROUP BY status").fetchall())
            oldest = connection.execute(
                "SELECT MIN(MAX(created,COALESCE(available_at,0))) FROM jobs "
                "WHERE status='queued' AND (available_at IS NULL OR available_at<=?)",
                (now,),
            ).fetchone()[0]
        return {"counts": counts, "oldest_ready_seconds": round(max(0.0, now - oldest), 3) if oldest else 0.0}

    def list_workers(self):
        now = time.time()
        with self.db() as connection:
            rows = connection.execute("SELECT * FROM workers ORDER BY id").fetchall()
        return [
            {**dict(row), "kinds": json.loads(row["kinds"]), "healthy": now - row["heartbeat"] < WORKER_STALE_SECONDS}
            for row in rows
        ]

    # --- backup -------------------------------------------------------------

    def backup(self):
        """Write a verified copy beside the database and keep the newest few."""
        folder = Path(self.path).parent / "backups"
        folder.mkdir(mode=0o700, exist_ok=True)
        stamp = time.time_ns() // 1_000_000
        target = folder / f"jobs-{stamp}.sqlite3"
        _copy_database(self.path, target)
        result = {"file": str(target), "bytes": target.stat().st_size, "verified": True}
        if self.ledger is not None:
            self.ledger.verify()  # never replace a good old copy with a damaged new one
            _copy_database(self.ledger.path, folder / f"ledger-{stamp}.sqlite3", "entries")
            result["ledger"] = str(folder / f"ledger-{stamp}.sqlite3")
        for name in ("jobs", "ledger"):
            for old in sorted(folder.glob(f"{name}-*.sqlite3"))[:-MAX_BACKUPS]:
                old.unlink()
        return result
