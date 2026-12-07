import json
import pandas as pd,numpy as np
from sklearn.metrics import average_precision_score
from data import Lake,EXP,dump
from robust_monitoring import statistics,score
lake=Lake();parts=[]
for t,a in lake.labels[lake.labels.phase.isin(['validation','test'])].groupby('timestamp_ms'):
 frames,_=lake.project(a);stats=statistics(lake,int(t),set(frames['services'].id.str.split('@').str[0]));scores,_=score(frames,stats);parts.append(a.merge(scores,on='row_id',validate='one_to_one'));print(int(t),flush=True)
d=pd.concat(parts,ignore_index=True);d.to_parquet(EXP/'monitoring/robust_predictions.parquet',index=False)
result={}
for phase,g in d.groupby('phase'):
 a=g.monitor_score>=3;result[phase]={'rows':len(g),'positives':int(g.target.sum()),'alerts':int(a.sum()),'true_alerts':int(g.loc[a,'target'].sum()),'precision':float(g.loc[a,'target'].mean()),'average_precision':float(average_precision_score(g.target,g.monitor_score))}
dump(EXP/'monitoring/robust_evaluation.json',result)
