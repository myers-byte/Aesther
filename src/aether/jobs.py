import sqlite3, time, uuid
from pathlib import Path
ALLOWED = {"host_snapshot", "vm_preflight", "capacity_estimate"}
class JobStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True); self.path = path
        with self.db() as c: c.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kind TEXT,status TEXT,created REAL)")
    def db(self): return sqlite3.connect(self.path, timeout=10)
    def submit(self, kind):
        if kind not in ALLOWED: raise ValueError("job kind is not allowlisted")
        row = (uuid.uuid4().hex, kind, "queued", time.time())
        with self.db() as c: c.execute("INSERT INTO jobs VALUES(?,?,?,?)", row)
        return {"id":row[0],"kind":kind,"status":row[2],"created":row[3]}
    def list(self):
        with self.db() as c:
            c.row_factory=sqlite3.Row
            return [dict(r) for r in c.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 100")]
