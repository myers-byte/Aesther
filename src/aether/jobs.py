import json, sqlite3, time, uuid
from pathlib import Path

ALLOWED = {"host_snapshot", "vm_preflight", "capacity_estimate"}

class JobStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, kind TEXT, status TEXT, created REAL,
                result TEXT, error TEXT, updated REAL)""")
            cols = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
            for name, decl in (("result", "TEXT"), ("error", "TEXT"), ("updated", "REAL")):
                if name not in cols:
                    c.execute(f"ALTER TABLE jobs ADD COLUMN {name} {decl}")

    def db(self):
        return sqlite3.connect(self.path, timeout=10)

    def submit(self, kind):
        if kind not in ALLOWED:
            raise ValueError("job kind is not allowlisted")
        now = time.time()
        row = (uuid.uuid4().hex, kind, "queued", now, None, None, now)
        with self.db() as c:
            c.execute("INSERT INTO jobs(id,kind,status,created,result,error,updated) VALUES(?,?,?,?,?,?,?)", row)
        return {"id": row[0], "kind": row[1], "status": row[2], "created": row[3]}

    def claim(self):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT id,kind FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
            if not row:
                return None
            now = time.time()
            changed = c.execute("UPDATE jobs SET status='running',updated=? WHERE id=? AND status='queued'", (now, row[0])).rowcount
            return {"id": row[0], "kind": row[1]} if changed else None

    def finish(self, job_id, result):
        with self.db() as c:
            c.execute("UPDATE jobs SET status='completed',result=?,updated=? WHERE id=? AND status='running'",
                      (json.dumps(result), time.time(), job_id))

    def fail(self, job_id, error):
        with self.db() as c:
            c.execute("UPDATE jobs SET status='failed',error=?,updated=? WHERE id=? AND status='running'",
                      (str(error)[:1000], time.time(), job_id))

    def list(self):
        with self.db() as c:
            c.row_factory = sqlite3.Row
            rows = [dict(r) for r in c.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 100")]
        for row in rows:
            if row.get("result"):
                row["result"] = json.loads(row["result"])
        return rows
