import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from aether.api import Handler
from aether.audit import AuditLog
from aether.jobs import JobStore
from aether.vm import VMManager

def test_local_api_health_jobs_and_meta(tmp_path):
    Handler.store=JobStore(tmp_path/"jobs.sqlite3")
    Handler.vm=VMManager(tmp_path/"vms",tmp_path/"guest.qcow2")
    Handler.audit=AuditLog(tmp_path/"audit.sqlite3")
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    base="http://127.0.0.1:{0}".format(server.server_address[1])
    try:
        with urllib.request.urlopen(base+"/api/health",timeout=3) as response:
            assert json.loads(response.read())["ok"] is True
        request=urllib.request.Request(base+"/api/jobs",data=json.dumps({"kind":"vm_preflight"}).encode(),
            headers={"Content-Type":"application/json"},method="POST")
        with urllib.request.urlopen(request,timeout=3) as response:
            assert json.loads(response.read())["status"]=="queued"
        with urllib.request.urlopen(base+"/api/meta/assessment",timeout=3) as response:
            assessment=json.loads(response.read())
            assert assessment["simulation"]["executed"] is False
        with urllib.request.urlopen(base+"/api/audit",timeout=3) as response:
            assert len(json.loads(response.read())["events"])>=1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
