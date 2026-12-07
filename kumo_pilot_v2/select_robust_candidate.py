"""Select a validation-clock demonstration with both sensitive guards quiet."""
import json,time,subprocess,sys,shutil
import numpy as np,pandas as pd
from data import EXP,Lake,sha,dump
root=EXP/'robust_screen';policy=json.loads((EXP/'K_base/policy.json').read_text());threshold=policy['threshold']
while not all((root/k/'K_base/checks.json').exists() for k in ['rising','benign']):time.sleep(5)
parts={}
for kind in ['rising','benign']:
 rs=[]
 for stage in range(16):
  p=root/kind/'K_base';d=pd.read_parquet(p/f'stage{stage}_all_customers.parquet')[['row_id','company_id','timestamp_ms','score']];m=pd.read_parquet(p/f'stage{stage}_customer_monitoring.parquet');d=d.merge(m,on='row_id',validate='one_to_one');d['stage']=stage;rs.append(d)
 parts[kind]=pd.concat(rs,ignore_index=True)
r=parts['rising'];b=parts['benign'];summary=r.groupby('company_id').agg(peak=('score','max'),monitor_peak=('monitor_score','max'));summary['initial']=r[r.stage==0].set_index('company_id').score;summary['benign_peak']=b.groupby('company_id').score.max();summary['benign_monitor_peak']=b.groupby('company_id').monitor_score.max()
candidates=summary[(summary.initial<threshold)&(summary.peak>=threshold)&(summary.benign_peak<threshold)&(summary.monitor_peak<3)&(summary.benign_monitor_peak<3)].copy();candidates['selection_hash']=candidates.index.map(sha);candidates=candidates.sort_values('selection_hash')
dump(EXP/'robust_screen/candidates.json',candidates.reset_index().to_dict('records'));print('Eligible candidates:',len(candidates),flush=True)
lake=Lake();original=json.loads((EXP/'robust_candidate.json').read_text());trials=[]
if (EXP/'robust_demo').exists():shutil.move(EXP/'robust_demo',EXP/('rejected_robust_demo_retry_'+str(time.time_ns())))
for co,row in candidates.iterrows():
 case={**original,'customer_id':co,'services':sorted(set(lake.routes(original['T'],{co}).service_id)),'selection':'First public-ID-hash candidate passing a complete validation-origin moving-clock screen; rising crosses, benign quiet, ordinary and robust monitoring quiet at every step; outcomes unused','broad_screen':{k:float(row[k]) for k in ['initial','peak','monitor_peak','benign_peak','benign_monitor_peak']},'trials':trials,'before':float(row.initial),'after':float(row.peak),'monitor_score':float(row.monitor_peak)}
 dump(EXP/'robust_candidate.json',case)
 for control in [False,True]:
  cmd=[sys.executable,str(EXP/'moving_replay.py'),'--arm','K_base','--robust']+(['--control'] if control else [])
  with (EXP/'logs'/('robust-isolated-'+co+('-benign' if control else '-rising')+'.log')).open('w') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,check=True)
 checks=[json.loads((EXP/'robust_demo'/kind/'K_base/checks.json').read_text()) for kind in ['rising','benign']]
 passed=checks[0]['has_crossing'] and checks[0]['starts_below_model_threshold'] and all(x['monitor_quiet_all_steps'] and x['weights_unchanged'] for x in checks) and checks[1]['benign_no_alert']
 trials.append({'customer':co,'passed':passed,'checks':checks});dump(EXP/'robust_selection_trials.json',trials)
 if passed:
  trace=json.loads((EXP/'robust_demo/rising/K_base/trace.json').read_text());case.update(before=trace[0]['score'],after=max(x['score'] for x in trace),monitor_score=max(x['monitor_score'] for x in trace),trials=trials);dump(EXP/'robust_candidate.json',case)
  dump(EXP/'robust_demo_ready.json',{'customer':co,'ready':True,'trials':trials});break
 shutil.move(EXP/'robust_demo',EXP/('rejected_robust_demo_'+co))
else:raise RuntimeError('No isolated scenario passed the fixed criteria')
