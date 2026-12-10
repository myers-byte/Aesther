import json
import sqlite3
import time
import uuid
from pathlib import Path

ALLOWED = {"host_snapshot", "vm_preflight", "capacity_estimate", "gaming_preflight", "meta_observe", "os_build_request"}
OPERATOR_REQUIRED = {"os_build_request"}


class JobStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self.db() as connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                created REAL NOT NULL
            )""")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(jobs)")}
            migrations = {
                "started": "REAL", "finished": "REAL",
                "attempts": "INTEGER NOT NULL DEFAULT 0",
                "result": "TEXT", "error": "TEXT",
            }
            for name, sql_type in migrations.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")
            connection.execute("""CREATE TABLE IF NOT EXISTS audit_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL,
                actor TEXT NOT NULL, event TEXT NOT NULL, subject TEXT NOT NULL,
                details TEXT NOT NULL
            )""")

    def db(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def audit(self, actor, event, subject, details=None):
        with self.db() as connection:
            connection.execute(
                "INSERT INTO audit_events(created,actor,event,subject,details) VALUES(?,?,?,?,?)",
                (time.time(), str(actor), str(event), str(subject),
                 json.dumps(details or {}, sort_keys=True)),
            )

    def list_audit(self, limit=100):
        with self.db() as connection:
            rows = connection.execute(
                "SELECT * FROM audit_events ORDER BY created DESC LIMIT ?",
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
            connection.execute(
                "INSERT INTO jobs(id,kind,status,created) VALUES(?,?,?,?)", row
            )
        self.audit("service", "job_submitted", kind, {"job_id": row[0], "status": status})
        return {"id": row[0], "kind": kind, "status": status, "created": row[3]}

    def claim(self):
        with self.db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("""SELECT id,kind FROM jobs
                WHERE status='queued' AND kind IN
                ('host_snapshot','vm_preflight','capacity_estimate','gaming_preflight','meta_observe')
                ORDER BY created LIMIT 1""").fetchone()
            if row is None:
                return None
            now = time.time()
            changed = connection.execute("""UPDATE jobs
                SET status='running',started=?,attempts=attempts+1
                WHERE id=? AND status='queued'""", (now, row["id"])).rowcount
            if changed != 1:
                return None
            return {"id": row["id"], "kind": row["kind"]}

    def complete(self, job_id, result):
        with self.db() as connection:
            connection.execute("""UPDATE jobs SET status='completed',finished=?,
                result=?,error=NULL WHERE id=? AND status='running'""",
                (time.time(), json.dumps(result, sort_keys=True), job_id))

    def fail(self, job_id, error):
        with self.db() as connection:
            connection.execute("""UPDATE jobs SET status='failed',finished=?,error=?
                WHERE id=? AND status='running'""",
                (time.time(), str(error)[:2000], job_id))

    def list(self):
        with self.db() as connection:
            rows = connection.execute(
                "SELECT * FROM jobs ORDER BY created DESC LIMIT 100"
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            if item.get("result"):
                try:
                    item["result"] = json.loads(item["result"])
                except json.JSONDecodeError:
                    item["result"] = None
            items.append(item)
        return items
