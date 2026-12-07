import json,time,subprocess,sys
from pathlib import Path
from data import EXP,dump
while True:
 p=EXP/'logs/chronos-full.exit'
 if p.exists() and p.read_text().strip()=='0' and (EXP/'chronos/observations.parquet').exists():break
 time.sleep(10)
for control in [False,True]:
 kind='benign' if control else 'rising'
 dump(EXP/'forecast_replay_queue.json',{'status':'generating','scenario':kind})
 cmd=[sys.executable,str(EXP/'moving_replay.py'),'--arm','K_plus_chronos','--forecast-only','--robust']
 if control:cmd.append('--control')
 with (EXP/'logs'/f'forecast-replay-{kind}.log').open('w') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,check=True)
dump(EXP/'forecast_replay_queue.json',{'status':'complete'})
