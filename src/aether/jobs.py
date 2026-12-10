import sqlite3,time,uuid
from pathlib import Path
ALLOWED={"host_snapshot","vm_preflight","capacity_estimate"}
class JobStore:
    def __init__(self,path):
        Path(path).parent.mkdir(parents=True,exist_ok=True); self.path=str(path)
        with self.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kind TEXT,status TEXT,created REAL,started REAL,finished REAL,result TEXT,error TEXT)""")
    def db(self):
        c=sqlite3.connect(self.path,timeout=10); c.row_factory=sqlite3.Row; return c
    def submit(self,kind):
        if kind not in ALLOWED: raise ValueError("job kind is not allowlisted")
        row=(uuid.uuid4().hex,kind,"queued",time.time())
        with self.db() as c: c.execute("INSERT INTO jobs(id,kind,status,created) VALUES(?,?,?,?)",row)
        return {"id":row[0],"kind":row[1],"status":row[2],"created":row[3]}
    def claim(self):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT id,kind FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
            if not row: return None
            changed=c.execute("UPDATE jobs SET status='running',started=? WHERE id=? AND status='queued'",(time.time(),row["id"])).rowcount
            return {"id":row["id"],"kind":row["kind"]} if changed else None
    def finish(self,job_id,result=None,error=None):
        import json
        with self.db() as c:
            c.execute("UPDATE jobs SET status=?,finished=?,result=?,error=? WHERE id=?",
            ("failed" if error else "succeeded",time.time(),json.dumps(result) if result is not None else None,error,job_id))
    def list(self):
        import json
        with self.db() as c: rows=[dict(r) for r in c.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 100")]
        for row in rows:
            if row.get("result"): row["result"]=json.loads(row["result"])
        return rows
