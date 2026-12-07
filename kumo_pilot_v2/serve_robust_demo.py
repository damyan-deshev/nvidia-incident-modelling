from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import json,subprocess,sys,threading
ROOT=Path(__file__).resolve().parent
job=None;lock=threading.Lock();handle=None
def read(p,default=None):
 try:return json.loads(p.read_text())
 except (FileNotFoundError,json.JSONDecodeError):return default
class Handler(BaseHTTPRequestHandler):
 def send(self,value,status=200):
  b=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_GET(self):
  if self.path=='/':
   b=(ROOT/'demo_robust.html').read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
  elif self.path=='/api/data':self.send(read(ROOT/'demo_payload.json',{}))
  elif self.path=='/api/live':self.send({'running':bool(job and job.poll() is None),'exit_code':None if job is None else job.poll(),'result':read(ROOT/'live/result.json')})
  else:self.send({'error':'Not found'},404)
 def do_POST(self):
  global job,handle
  if self.path!='/api/step':return self.send({'error':'Not found'},404)
  try:
   body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));arm=body['arm'];kind=body['kind'];stage=int(body['stage'])
   assert arm in ['K_base','K_plus_chronos'] and kind in ['rising','benign'] and 0<=stage<16
   assert (ROOT/'robust_demo'/kind/arm/'frames'/f'stage{stage}').is_dir()
  except Exception:return self.send({'error':'Scenario is unavailable'},400)
  with lock:
   if job and job.poll() is None:return self.send({'error':'Inference is running'},409)
   if handle:handle.close()
   handle=(ROOT/'logs/live-step.log').open('w');job=subprocess.Popen([sys.executable,str(ROOT/'demo_step_robust.py'),'--arm',arm,'--kind',kind,'--stage',str(stage)],stdout=handle,stderr=subprocess.STDOUT,cwd=ROOT.parent)
  self.send({'started':True},202)
if __name__=='__main__':
 print('http://127.0.0.1:8875',flush=True);ThreadingHTTPServer(('127.0.0.1',8875),Handler).serve_forever()
