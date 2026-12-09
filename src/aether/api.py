import json, os
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from .host import snapshot
from .jobs import JobStore
from .architecture import registry
from .coverage import coverage\nfrom .resources import snapshot as resource_snapshot
ROOT=Path(__file__).resolve().parents[2]
ACTIONS={"os_build":"os/build-os.sh","vm_preflight":"scripts/run-vm.sh","platform_verify":"scripts/verify-platform.sh","gaming_preflight":"scripts/gaming-mode.sh","meta_observe":"scripts/meta-agent.sh"}
class Handler(BaseHTTPRequestHandler):
 store=None
 def send_json(self,status,obj):
  b=json.dumps(obj).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(b))); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(b)
 def do_GET(self):
  p=urlparse(self.path).path
  if p=='/':
   b=(ROOT/'ui/index.html').read_bytes(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'"); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
  if p=='/api/health': return self.send_json(200,{'ok':True,'service':'aether-control','version':'0.3.0'})
  if p=='/metrics':
   s=snapshot(); caps=s['capabilities']
   lines=['# HELP aether_cpu_threads Logical CPU threads visible to the process.','# TYPE aether_cpu_threads gauge',f"aether_cpu_threads {s.get('cpu_count') or 0}",'# HELP aether_kvm_available Whether KVM is accessible.','# TYPE aether_kvm_available gauge',f"aether_kvm_available {1 if caps.get('kvm') else 0}",'# HELP aether_vfio_available Whether VFIO is present.','# TYPE aether_vfio_available gauge',f"aether_vfio_available {1 if caps.get('vfio') else 0}"]
   body=('\n'.join(lines)+'\n').encode()
   self.send_response(200); self.send_header('Content-Type','text/plain; version=0.0.4; charset=utf-8'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body); return
  if p=='/api/host': return self.send_json(200,snapshot())
  if p=='/api/capabilities': return self.send_json(200,snapshot()['capabilities'])\n  if p=='/api/resources': return self.send_json(200,resource_snapshot())
  if p=='/api/architecture': return self.send_json(200,registry())
  if p=='/api/coverage': return self.send_json(200,coverage())
  if p=='/api/jobs': return self.send_json(200,{'jobs':self.store.list()})
  return self.send_json(404,{'error':'not found'})
 def do_POST(self):
  p=urlparse(self.path).path
  if p not in {'/api/jobs','/api/actions'}: return self.send_json(404,{'error':'not found'})
  try:
   n=int(self.headers.get('Content-Length','0'))
   if n<1 or n>1024: return self.send_json(413,{'error':'request size must be 1..1024 bytes'})
   d=json.loads(self.rfile.read(n))
   if p=='/api/jobs': result=self.store.submit(str(d.get('kind','')))
   else:
    action=str(d.get('action',''))
    if action not in ACTIONS: return self.send_json(400,{'error':'action is not allowlisted'})
    kind='host_snapshot' if action=='platform_verify' else 'vm_preflight' if action in {'vm_preflight','os_build'} else 'capacity_estimate'
    result=self.store.submit(kind)
    result.update({'requested_action':action,'implementation':ACTIONS[action],'execution':'queued-for-explicit-host-operator'})
   return self.send_json(202,result)
  except (ValueError,json.JSONDecodeError) as e: return self.send_json(400,{'error':str(e)})
 def log_message(self,fmt,*args): print("aether-api:",fmt%args)
def main():
 Handler.store=JobStore(os.environ.get('AETHER_DB','var/jobs.sqlite3')); host=os.environ.get('AETHER_HOST','127.0.0.1'); port=int(os.environ.get('AETHER_PORT','8787'))
 print(f'AETHER control plane at http://{host}:{port}'); ThreadingHTTPServer((host,port),Handler).serve_forever()
if __name__=='__main__': main()
