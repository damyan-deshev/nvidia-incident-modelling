"""Sync finished remote artifacts; never start CPU fallback for a missing GPU cache."""
import json,time,subprocess,shlex
from data import EXP,dump
SSH=['ssh','-i','/Users/damyandeshev/.ssh/ariadne_192_168_1_117_ed25519','-o','BatchMode=yes','deshev@192.168.1.117']
REMOTE='/home/deshev/experiments/nvidia-incident-modelling/kumo_pilot_v2'
def read(name):
 r=subprocess.run(SSH+['cat '+shlex.quote(REMOTE+'/'+name)],capture_output=True,text=True)
 return r.stdout.strip() if r.returncode==0 else ''
def sync():
 dest=EXP/'chronos';dest.mkdir(exist_ok=True)
 model=dest/'model'
 if not model.exists():model.symlink_to('../../kumo_experiment/chronos/model',target_is_directory=True)
 subprocess.run(['rsync','-a','--exclude=model','--exclude=diagnostics','-e',shlex.join(SSH[:-1]),'deshev@192.168.1.117:'+REMOTE+'/chronos/',str(dest)+'/'],check=True)
while read('logs/chronos-full.exit')!='0':time.sleep(15)
sync();dump(EXP/'forecast_sync.json',{'backtest_ready':True,'replay_ready':False})
while True:
 try:done=json.loads(read('forecast_replay_queue.json')).get('status')=='complete'
 except Exception:done=False
 if done:break
 time.sleep(15)
sync();dump(EXP/'forecast_sync.json',{'backtest_ready':True,'replay_ready':True})
