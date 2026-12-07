"""Frozen adaptive monitoring comparator on the same hourly receipts as Kumo."""
import json
import numpy as np
import pandas as pd
from data import EXP, Lake, METRICS, dump

SPEC = {
 'name': 'Adaptive hourly telemetry monitoring',
 'scope': 'local comparator; hourly observations and six-hour window',
 'baseline': 'prior 168 hours excluding latest six, available as of decision cutoff',
 'detectors': 'upward max z-score for error, latency, CPU, memory; two-sided request-count max z-score',
 'customer_rule': 'maximum detector score across every currently reachable service',
 'threshold_selection': '99th percentile of all-calendar validation scores, higher interpolation; same nominal workload policy as Kumo',
 'persistence': 'one evaluation; no duration suppression',
 'missingness': 'missing detectors do not assert healthy; report observed detector count',
 'selection_order': 'freeze comparator before examining any demo candidate',
 'monitoring_baseline_is_simulated': True
}

def score_frames(frames):
 s=frames['services'].copy();cols=[m+'_recent_max_z' for m in METRICS]
 z=s[cols].copy()
 # Traffic decreases are also observable anomalies. abs(max(z)) misses a
 # large negative observation when the window also contains a normal one.
 traffic=frames['metrics'][['service_key',METRICS[0]]].merge(
  s[['id',METRICS[0]+'_history_mean',METRICS[0]+'_history_std']],
  left_on='service_key',right_on='id',validate='many_to_one')
 traffic['abs_z']=((traffic[METRICS[0]]-traffic[METRICS[0]+'_history_mean'])/traffic[METRICS[0]+'_history_std']).abs()
 z[cols[0]]=s.id.map(traffic.groupby('service_key').abs_z.max())
 s['monitor_score']=z.max(axis=1).clip(lower=0)
 s['observed_detectors']=z.notna().sum(axis=1)
 r=frames['routes'][['customer_id','service_key']].drop_duplicates().merge(s[['id','monitor_score','observed_detectors']],left_on='service_key',right_on='id',validate='many_to_one')
 return r.groupby('customer_id').agg(monitor_score=('monitor_score','max'),observed_detectors=('observed_detectors','sum')).reset_index().rename(columns={'customer_id':'row_id'}), s

def main():
 out=EXP/'monitoring';out.mkdir(exist_ok=True);dump(out/'spec.json',SPEC)
 lake=Lake();parts=[]
 for t,g in lake.labels[lake.labels.phase.isin(['validation','test'])].groupby('timestamp_ms'):
  frames,_=lake.project(g);scores,_=score_frames(frames)
  parts.append(g.merge(scores,on='row_id',validate='one_to_one'))
  print(json.dumps({'origin':int(t),'phase':g.phase.iloc[0],'rows':len(g)}),flush=True)
 d=pd.concat(parts,ignore_index=True);v=d[d.phase=='validation']
 threshold=float(np.quantile(v.monitor_score,.99,method='higher'))
 policy={**SPEC,'threshold_z':threshold,'validation_rows':len(v),'validation_alerts':int((v.monitor_score>=threshold).sum())}
 dump(out/'policy.json',policy)
 d['monitor_alert']=d.monitor_score>=threshold;d.to_parquet(out/'predictions.parquet',index=False)
 summary={}
 for phase,g in d.groupby('phase'):
  a=g.monitor_alert;y=g.target
  summary[phase]={'rows':len(g),'positives':int(y.sum()),'alerts':int(a.sum()),'true_alerts':int((a&y).sum()),'precision':float(y[a].mean()),'recall':float((a&y).sum()/y.sum())}
 dump(out/'evaluation.json',summary);print(json.dumps(summary,indent=2),flush=True)

if __name__=='__main__':main()
