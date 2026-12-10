import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse
from .config import UI_FILE,DATA_DIR,API_HOST,API_PORT,MAX_BODY_BYTES
from .host import snapshot
from .jobs import JobStore
from .metrics import render as render_metrics
from .security import require_loopback
from .vm import VMManager,VMError
from .worker import JobWorker
from .audit import AuditLog
from .meta import MetaEngine

class Handler(BaseHTTPRequestHandler):
    store=None; vm=None; audit=None
    def log_message(self,fmt,*args): print("aether-api: "+fmt%args)
    def send_json(self,status,obj):
        body=json.dumps(obj,default=str).encode()
        self.send_response(status); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body))); self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","no-store"); self.end_headers(); self.wfile.write(body)
    def read_json(self):
        n=int(self.headers.get("Content-Length","0"))
        if n<0 or n>MAX_BODY_BYTES: raise ValueError("request body too large")
        value=json.loads(self.rfile.read(n) if n else b"{}")
        if not isinstance(value,dict): raise ValueError("JSON body must be an object")
        return value
    def do_GET(self):
        path=urlparse(self.path).path
        if path=="/":
            body=UI_FILE.read_bytes()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(body))); self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers(); self.wfile.write(body)
        elif path=="/api/health": self.send_json(200,{"ok":True,"service":"aether-control","version":"0.3.0"})
        elif path=="/api/host": self.send_json(200,snapshot())
        elif path=="/api/jobs": self.send_json(200,{"jobs":self.store.list()})
        elif path=="/api/vm": self.send_json(200,self.vm.status())
        elif path=="/api/preflight": self.send_json(200,self.vm.preflight())
        elif path=="/api/meta/assessment":
            result=MetaEngine(self.vm).assess()
            self.audit.record("meta_assessment",{"finding_count":len(result["findings"]),"proposal_count":len(result["proposals"])})
            self.send_json(200,result)
        elif path=="/api/audit": self.send_json(200,{"events":self.audit.list()})
        elif path=="/api/capabilities":
            self.send_json(200,{"implemented":["host-telemetry","allowlisted-job-worker","qemu-tcg-kvm-launch","vm-lifecycle","qcow2-disk-create","offline-disk-snapshot","prometheus-metrics","buildroot-x86_64-scaffold","policy-evaluation","meta-assessment","local-audit-log"],
            "hardware_gated":["kvm-acceleration","vfio-gpu-passthrough","preempt-rt-latency","secure-boot-tpm","gpu-compute"],
            "not_integrated":["cloud-hypervisor","firecracker","multi-architecture-images","distributed-nats-workers","signed-model-registry","graphical-os-image","ostree-updates","confidential-vms"]})
        elif path=="/metrics":
            body=render_metrics().encode(); self.send_response(200)
            self.send_header("Content-Type","text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
        else: self.send_json(404,{"error":"not found"})
    def do_POST(self):
        path=urlparse(self.path).path
        try:
            data=self.read_json()
            if path=="/api/jobs":
                result=self.store.submit(str(data.get("kind","")))
                self.audit.record("job_queued",{"job_id":result["id"],"kind":result["kind"]})
                self.send_json(202,result); return
            if path=="/api/vm/disk": result=self.vm.create_disk(data.get("size_gib",16))
            elif path=="/api/vm/start": result=self.vm.start(data.get("memory_mib",2048),data.get("cpus",2),data.get("accelerator","auto"))
            elif path=="/api/vm/stop": result=self.vm.stop()
            elif path=="/api/vm/pause": result=self.vm.pause()
            elif path=="/api/vm/resume": result=self.vm.resume()
            elif path=="/api/vm/snapshot": result=self.vm.snapshot(data.get("name",""))
            else: self.send_json(404,{"error":"not found"}); return
            self.audit.record("vm_action",{"route":path,"result":result})
            self.send_json(201 if path in ("/api/vm/disk","/api/vm/snapshot") else 200,result)
        except (ValueError,json.JSONDecodeError,VMError) as exc:
            self.audit.record("request_rejected",{"route":path,"reason":str(exc)})
            self.send_json(400,{"error":str(exc)})
        except Exception as exc:
            self.audit.record("request_failed",{"route":path,"error":"{0}: {1}".format(type(exc).__name__,exc)})
            self.send_json(500,{"error":"{0}: {1}".format(type(exc).__name__,exc)})

def main():
    require_loopback(API_HOST); DATA_DIR.mkdir(parents=True,exist_ok=True)
    Handler.store=JobStore(DATA_DIR/"jobs.sqlite3")
    Handler.vm=VMManager()
    Handler.audit=AuditLog(DATA_DIR/"audit.sqlite3")
    worker=JobWorker(Handler.store); worker.start()
    server=ThreadingHTTPServer((API_HOST,API_PORT),Handler)
    print("AETHER control plane at http://{0}:{1}".format(API_HOST,API_PORT))
    try: server.serve_forever()
    finally: server.server_close(); worker.stop()
if __name__=="__main__": main()
