"""Independent checks of saved replay inputs, monitoring and frozen artifacts."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from data import EXP,Lake,H,DAY,METRICS,fingerprint,dump
from monitoring import score_frames

def main():
 checks={};details={}
 for kind in ['rising','benign']:
  for arm in ['K_base','K_plus_chronos']:
   folder=EXP/'demo'/kind/arm
   if not (folder/'trace.json').exists():continue
   trace=json.loads((folder/'trace.json').read_text());deltas=[];maxes=[]
   for r in trace:
    frames={p.stem:pd.read_parquet(p) for p in (folder/'frames'/f"stage{r['stage']}").glob('*.parquet')}
    assert fingerprint(frames)==r['input_hash']
    m,s=score_frames(frames);target=m[m.row_id=='SIM-'+r['customer_id']+'@'+str(r['T'])].iloc[0]
    deltas.append(abs(float(target.monitor_score)-r['monitor_score']));maxes.append(float(target.monitor_score))
    assert not frames['metrics'].age_hours.lt(0).any()
    assert not frames['metrics'].delay_hours.gt(frames['metrics'].age_hours+1e-10).any()
    assert not frames['customers'].target.any()
    policy=json.loads((EXP/arm/'policy.json').read_text())
    assert r['threshold']==policy['threshold'] and r['model_sha256']==policy['model_sha256']
    assert r['alert']==(r['score']>=r['threshold'])
    if arm=='K_plus_chronos':
     base=EXP/'demo'/kind/'K_base'/'frames'/f"stage{r['stage']}"
     assert all(d.equals(pd.read_parquet(base/(n+'.parquet'))) for n,d in frames.items() if n!='forecasts')
   assert max(deltas)<1e-9, (kind,arm,max(deltas))
   checks[kind+'_'+arm+'_receipts_clocks_policy']=True
   checks[kind+'_'+arm+'_all_monitoring_quiet']=max(maxes)<3
   details[kind+'_'+arm]={'stages':len(trace),'monitoring_max':max(maxes),'monitor_revision_max_difference':max(deltas)}
 # Exercise both sides of the actual traffic detector, including a negative
 # outlier hidden by a normal maximum. This catches abs(max(z)) mistakes.
 s=pd.DataFrame({'id':['s'],**{m+'_history_mean':[10.] for m in METRICS},**{m+'_history_std':[1.] for m in METRICS},**{m+'_recent_max_z':[0.] for m in METRICS}})
 f={'services':s,'routes':pd.DataFrame({'customer_id':['c'],'service_key':['s']}),'metrics':pd.DataFrame({'service_key':['s','s'],'request_count':[10.,6.9]})}
 m,_=score_frames(f);checks['negative_traffic_anomaly_detected']=float(m.monitor_score.iloc[0])>3
 f['metrics'].request_count=[10.,7.1];m,_=score_frames(f);checks['below_threshold_quiet']=float(m.monitor_score.iloc[0])<3
 # Future telemetry and late receipts must not enter current projections.
 lake=Lake();t=int(lake.labels.timestamp_ms.min());a=lake.labels[lake.labels.timestamp_ms==t]
 base,_=lake.project(a);extra=lake.telemetry[lake.telemetry.service_id.isin(lake.routes(t,set(a.company_id)).service_id)].iloc[[0]].copy()
 extra['telemetry_id']='AUDIT-FUTURE';extra['timestamp_ms']=t-H;extra['available_at_ms']=t+1
 for metric in METRICS:extra[metric]=1e8
 future,_=lake.project(a,extra_metrics=extra);checks['unavailable_telemetry_invariant']=fingerprint(base)==fingerprint(future)
 extra['timestamp_ms']=t+1;extra['available_at_ms']=t
 future,_=lake.project(a,extra_metrics=extra);checks['future_event_time_invariant']=fingerprint(base)==fingerprint(future)
 result={'passed':all(checks.values()),'checks':checks,'details':details};dump(EXP/'replay_acceptance.json',result)
 print(json.dumps(result,indent=2));assert result['passed']
if __name__=='__main__':main()
