"""Sequential training continuation; every arm has its own persistent bundle."""
import json,subprocess,sys,time
from pathlib import Path
from data import EXP,dump
import pandas as pd

while not (EXP/'K_base/evaluation.json').exists():time.sleep(5)
jobs=[('K_base',20261205),('K_base',20261206),('K_plus_chronos',None),('K_plus_chronos',20261205),('K_plus_chronos',20261206)]
for arm,seed in jobs:
 name=arm+('' if seed is None else '_seed'+str(seed))
 if (EXP/name/'evaluation.json').exists():continue
 if arm=='K_plus_chronos':
  while True:
   p=EXP/'chronos/observations.parquet'
   try:
    origins=set(pd.read_parquet(p,columns=['origin_ms']).origin_ms) if p.exists() else set()
    anchors=pd.read_parquet(EXP/'prepared/anchors.parquet',columns=['phase','timestamp_ms'])
    ready=set(anchors.loc[anchors.phase=='train','timestamp_ms']).issubset(origins)
   except Exception:ready=False
   if ready:break
   dump(EXP/'training_queue.json',{'status':'waiting_for_forecasts','next':name});time.sleep(15)
 cmd=[sys.executable,str(EXP/'run_kumo.py'),'--arm',arm,'--accelerator','mps']
 if seed is not None:cmd+=['--seed',str(seed)]
 dump(EXP/'training_queue.json',{'status':'training','current':name})
 with (EXP/'logs'/f'{name}.log').open('w') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,check=True)
dump(EXP/'training_queue.json',{'status':'complete'})
