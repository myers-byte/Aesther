import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from .host import snapshot
from .jobs import JobStore
ROOT=Path(__file__).resolve().parents[2]
class Handler(BaseHTTPRequestHandler):
 store=None
 def send_json(self,status,obj):
  b=json.dumps(obj).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(b))); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(b)
 def do_GET(self):
  p=urlparse(self.path).path
  if p=='/':
   b=(ROOT/'ui/index.html').read_bytes(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
  if p=='/api/health': return self.send_json(200,{'ok':True,'service':'aether-control'})
  if p=='/api/host': return self.send_json(200,snapshot())
  if p=='/api/jobs': return self.send_json(200,{'jobs':self.store.list()})
  return self.send_json(404,{'error':'not found'})
 def do_POST(self):
  if urlparse(self.path).path!='/api/jobs': return self.send_json(404,{'error':'not found'})
  try:
   n=int(self.headers.get('Content-Length','0'))
   if n>1024: return self.send_json(413,{'error':'request too large'})
   d=json.loads(self.rfile.read(n) or b'{}'); return self.send_json(202,self.store.submit(str(d.get('kind',''))))
  except (ValueError,json.JSONDecodeError) as e: return self.send_json(400,{'error':str(e)})
def main():
 Handler.store=JobStore('var/jobs.sqlite3'); host='127.0.0.1'; port=8787
 print(f'AETHER control plane at http://{host}:{port}'); ThreadingHTTPServer((host,port),Handler).serve_forever()
if __name__=='__main__': main()
