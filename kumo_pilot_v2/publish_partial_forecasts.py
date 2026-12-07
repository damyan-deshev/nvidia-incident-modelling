"""Publish completed origin observations atomically; cache generation continues."""
import json,time,subprocess,shlex
from data import EXP,dump
SSH=['ssh','-i','/Users/damyandeshev/.ssh/ariadne_192_168_1_117_ed25519','-o','BatchMode=yes','deshev@192.168.1.117']
REMOTE='/home/deshev/experiments/nvidia-incident-modelling'
code="""import json,pathlib,pandas as pd
r=pathlib.Path('/home/deshev/experiments/nvidia-incident-modelling/kumo_pilot_v2')
p=json.loads((r/'chronos/progress.json').read_text())
d=pd.concat([pd.read_parquet(pathlib.Path(x)/'observations.parquet') for x in p['paths']],ignore_index=True)
out=r/'prepared/partial_forecasts.parquet';d.to_parquet(out,index=False)
print(p['completed'])
"""
while not (EXP/'forecast_sync.json').exists():
 cmd='podman exec strix-halo-llm-finetuning '+REMOTE+'/.venv/bin/python -c '+shlex.quote(code)
 result=subprocess.run(SSH+[cmd],capture_output=True,text=True,check=True)
 dest=EXP/'chronos';dest.mkdir(exist_ok=True)
 subprocess.run(['scp','-q','-i',SSH[2],SSH[-1]+':'+REMOTE+'/kumo_pilot_v2/prepared/partial_forecasts.parquet',str(dest/'observations.partial.parquet')],check=True)
 # The full sync has priority; never replace its complete observations.
 if not (EXP/'forecast_sync.json').exists():(dest/'observations.partial.parquet').replace(dest/'observations.parquet')
 print('Published origins:',result.stdout.strip(),flush=True)
 time.sleep(45)
