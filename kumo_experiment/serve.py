"""Local viewer and launcher for actual Kumo receipt replays."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import argparse,json,subprocess,sys,threading,time
ROOT=Path(__file__).resolve().parent
lock=threading.Lock();jobs={};handles=[]

def read(path,default=None):
 try:return json.loads(path.read_text())
 except (FileNotFoundError,json.JSONDecodeError):return default
class Handler(BaseHTTPRequestHandler):
 def send_json(self,value,status=200):
  b=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_GET(self):
  if self.path=='/':
   b=(ROOT/'index.html').read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
  elif self.path=='/api/status':
   data={'case':read(ROOT/'replay_case.json'),'arms':{}}
   for arm in ['K_base','K_plus_chronos']:
    proc=jobs.get(arm)
    data['arms'][arm]={'evaluation':read(ROOT/arm/'evaluation.json'),'policy':read(ROOT/arm/'policy.json'),'trace':read(ROOT/arm/'replay/trace.json',[]),'checks':read(ROOT/arm/'replay/checks.json'),'running':bool(proc and proc.poll() is None),'exit_code':None if not proc else proc.poll()}
   self.send_json(data)
  else:self.send_json({'error':'Not found'},404)
 def do_POST(self):
  if self.path!='/api/replay':return self.send_json({'error':'Not found'},404)
  try:
   data=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))))
   arm=data['arm'];assert arm in ['K_base','K_plus_chronos']
   assert (ROOT/arm/'model').is_dir()
  except Exception:return self.send_json({'error':'Unknown or unavailable model'},400)
  with lock:
   if any(p.poll() is None for p in jobs.values()):return self.send_json({'error':'Replay is running'},409)
   fh=(ROOT/'logs'/f'{arm}-ui-replay.log').open('w');handles.append(fh)
   jobs[arm]=subprocess.Popen([sys.executable,str(ROOT/'replay.py'),'--arm',arm,'--accelerator','mps'],cwd=ROOT.parent,stdout=fh,stderr=subprocess.STDOUT)
  self.send_json({'started':arm},202)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8874);a=p.parse_args();print(f'http://127.0.0.1:{a.port}',flush=True);ThreadingHTTPServer(('127.0.0.1',a.port),Handler).serve_forever()
