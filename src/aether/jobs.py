import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ALLOWED = {
    "host_snapshot",
    "vm_preflight",
    "capacity_estimate",
    "gaming_preflight",
    "meta_observe",
    "os_build_request",
}
OPERATOR_REQUIRED = {"os_build_request"}


def _bounded_limit(name, default, minimum, maximum):
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


MAX_ACTIVE_JOBS = _bounded_limit("AETHER_MAX_ACTIVE_JOBS", 1000, 1, 10000)
MAX_AUDIT_EVENTS = _bounded_limit("AETHER_MAX_AUDIT_EVENTS", 10000, 100, 100000)
MAX_TERMINAL_JOBS = _bounded_limit("AETHER_MAX_TERMINAL_JOBS", 5000, 100, 100000)
MAX_JOB_ATTEMPTS = _bounded_limit("AETHER_MAX_JOB_ATTEMPTS", 3, 1, 10)
JOB_LEASE_SECONDS = _bounded_limit("AETHER_JOB_LEASE_SECONDS", 120, 5, 3600)
RETRY_BASE_SECONDS = _bounded_limit("AETHER_RETRY_BASE_SECONDS", 2, 0, 300)


class JobQueueFull(RuntimeError):
    """Raised when the bounded operator job queue has no capacity."""


class JobStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self.db() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                created REAL NOT NULL
            )""")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(jobs)")}
            migrations = {
                "started": "REAL",
                "finished": "REAL",
                "attempts": "INTEGER NOT NULL DEFAULT 0",
                "result": "TEXT",
                "error": "TEXT",
                "available_at": "REAL",
                "lease_expires": "REAL",
                "lease_token": "TEXT",
            }
            for name, sql_type in migrations.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")
            # Jobs created by older versions have no lease timestamp. Treat
            # those orphaned running rows as expired during the first upgrade.
            connection.execute("UPDATE jobs SET lease_expires=0 WHERE status='running' AND lease_expires IS NULL")
            connection.execute("""CREATE TABLE IF NOT EXISTS audit_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL,
                actor TEXT NOT NULL, event TEXT NOT NULL, subject TEXT NOT NULL,
                details TEXT NOT NULL
            )""")

    @contextmanager
    def db(self):
        """Yield a connection that commits on success, rolls back on error and always closes."""
        connection = sqlite3.connect(self.path, timeout=10)
        connection.execute("PRAGMA busy_timeout=10000")
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def audit(self, actor, event, subject, details=None):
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

    def submit(self, kind):
        if kind not in ALLOWED:
            raise ValueError("job kind is not allowlisted")
        status = "awaiting_operator" if kind in OPERATOR_REQUIRED else "queued"
        row = (uuid.uuid4().hex, kind, status, time.time())
        with self.db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running','awaiting_operator')"
            ).fetchone()[0]
            if active >= MAX_ACTIVE_JOBS:
                raise JobQueueFull("job queue is full; retry after active work completes")
            connection.execute("INSERT INTO jobs(id,kind,status,created) VALUES(?,?,?,?)", row)
        self.audit("service", "job_submitted", kind, {"job_id": row[0], "status": status})
        return {"id": row[0], "kind": kind, "status": status, "created": row[3]}

    def claim(self):
        with self.db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            # Recover work whose worker disappeared while holding a lease.
            # Attempts are bounded so a poison job cannot cycle forever.
            connection.execute(
                """UPDATE jobs SET
                status=CASE WHEN attempts>=? THEN 'failed' ELSE 'queued' END,
                finished=CASE WHEN attempts>=? THEN ? ELSE NULL END,
                available_at=?, lease_expires=NULL, lease_token=NULL,
                error='worker lease expired; job recovered'
                WHERE status='running' AND lease_expires IS NOT NULL
                  AND lease_expires<=?""",
                (MAX_JOB_ATTEMPTS, MAX_JOB_ATTEMPTS, now, now, now),
            )
            self._prune_terminal_jobs(connection)
            row = connection.execute(
                """SELECT id,kind FROM jobs
                WHERE status='queued' AND (available_at IS NULL OR available_at<=?) AND kind IN
                ('host_snapshot','vm_preflight','capacity_estimate','gaming_preflight','meta_observe')
                ORDER BY created,id LIMIT 1""",
                (now,),
            ).fetchone()
            if row is None:
                return None
            lease_token = uuid.uuid4().hex
            changed = connection.execute(
                """UPDATE jobs
                SET status='running',started=?,attempts=attempts+1,
                    lease_expires=?,lease_token=?,available_at=NULL
                WHERE id=? AND status='queued'""",
                (now, now + JOB_LEASE_SECONDS, lease_token, row["id"]),
            ).rowcount
            if changed != 1:
                return None
            return {"id": row["id"], "kind": row["kind"], "lease_token": lease_token}

    def _prune_terminal_jobs(self, connection):
        connection.execute(
            "DELETE FROM jobs WHERE status IN ('completed','failed') AND id NOT IN "
            "(SELECT id FROM jobs WHERE status IN ('completed','failed') "
            "ORDER BY created DESC,id DESC LIMIT ?)",
            (MAX_TERMINAL_JOBS,),
        )

    def complete(self, job_id, lease_token, result):
        with self.db() as connection:
            now = time.time()
            changed = connection.execute(
                """UPDATE jobs SET status='completed',finished=?,
                result=?,error=NULL,lease_expires=NULL,lease_token=NULL
                WHERE id=? AND status='running' AND lease_token=? AND lease_expires>?""",
                (now, json.dumps(result, sort_keys=True), job_id, lease_token, now),
            ).rowcount
            if changed:
                self._prune_terminal_jobs(connection)
            return changed == 1

    def fail(self, job_id, lease_token, error):
        with self.db() as connection:
            now = time.time()
            row = connection.execute(
                "SELECT attempts FROM jobs WHERE id=? AND status='running' AND lease_token=? AND lease_expires>?",
                (job_id, lease_token, now),
            ).fetchone()
            if row is None:
                return False
            attempts = int(row["attempts"])
            retry = attempts < MAX_JOB_ATTEMPTS
            delay = RETRY_BASE_SECONDS * (2 ** max(0, attempts - 1))
            changed = connection.execute(
                """UPDATE jobs SET
                status=?,finished=?,available_at=?,lease_expires=NULL,lease_token=NULL,error=?
                WHERE id=? AND status='running' AND lease_token=? AND lease_expires>?""",
                (
                    "queued" if retry else "failed",
                    None if retry else now,
                    now + delay if retry else None,
                    str(error)[:2000],
                    job_id,
                    lease_token,
                    now,
                ),
            ).rowcount
            if changed != 1:
                return False
            self._prune_terminal_jobs(connection)
            return retry

    def list(self):
        with self.db() as connection:
            rows = connection.execute("SELECT * FROM jobs ORDER BY created DESC,id DESC LIMIT 100").fetchall()
        items = []
        for row in rows:
            item = dict(row)
            # Fencing credentials are internal worker state, never API/UI data.
            item.pop("lease_token", None)
            if item.get("result"):
                try:
                    item["result"] = json.loads(item["result"])
                except json.JSONDecodeError:
                    item["result"] = None
            items.append(item)
        return items
