"""Compute each receipt-release Chronos view on Strix before score handoff."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from data import Lake,EXP,dump
from forecast import Forecaster
l=Lake();case=json.loads((EXP/'replay_case.json').read_text());a=l.labels[l.labels.timestamp_ms==case['T']]
f=Forecaster('cuda','float16');withheld=list(case['withheld']);rows=[]
for i in range(4):
 if i:withheld.remove(case['withheld'][i-1])
 observations,path=f.origin(l,case['T'],set(a.company_id),withheld=withheld,mode='replay')
 rows.append({'stage':i,'withheld':list(withheld),'cache_key':path.name})
 dump(EXP/'chronos/replay_forecast_views.json',rows)
