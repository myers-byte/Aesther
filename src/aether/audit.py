"""Append-only application audit event store (local development baseline)."""
import json,sqlite3,time,uuid
from pathlib import Path
class AuditLog:
    def __init__(self,path):
        Path(path).parent.mkdir(parents=True,exist_ok=True); self.path=str(path)
        with self.db() as c:
            c.execute("CREATE TABLE IF NOT EXISTS audit(id TEXT PRIMARY KEY,created REAL,event TEXT,actor TEXT,details TEXT)")
    def db(self): return sqlite3.connect(self.path,timeout=10)
    def record(self,event,details=None,actor="local"):
        row=(uuid.uuid4().hex,time.time(),str(event),str(actor),json.dumps(details or {},sort_keys=True))
        with self.db() as c: c.execute("INSERT INTO audit VALUES(?,?,?,?,?)",row)
        return {"id":row[0],"created":row[1],"event":row[2],"actor":row[3],"details":json.loads(row[4])}
    def list(self,limit=100):
        limit=max(1,min(int(limit),500))
        with self.db() as c:
            rows=c.execute("SELECT id,created,event,actor,details FROM audit ORDER BY created DESC LIMIT ?",(limit,)).fetchall()
        return [{"id":r[0],"created":r[1],"event":r[2],"actor":r[3],"details":json.loads(r[4])} for r in rows]
