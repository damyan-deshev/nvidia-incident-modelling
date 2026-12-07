"""Controlled validation-origin sensitivity study with a strict frozen guard.

No outcomes are used to choose customers. Synthetic receipt values are bounded
by each service's actually available historical mean/std. All scores come from
the frozen Kumo model. This study selects a demonstration, not an evaluation set.
"""
import copy,json,time
import numpy as np
import pandas as pd
from data import Lake,EXP,H,METRICS,sha,dump,write_frames,fingerprint
from run_kumo import graph_from,predict,apply_cal,bundle_hash
from robust_monitoring import statistics,score as robust_score
import torch,random
from kumo.engine import configure,Trainer

def main():
 out=EXP/'robust_discovery';out.mkdir(exist_ok=True);(out/'supervision').mkdir(exist_ok=True)
 configure(scratch_dir=str(out/'scratch'))
 lake=Lake();trainer=Trainer.load(EXP/'K_base/model',accelerator='mps')
 policy=json.loads((EXP/'K_base/policy.json').read_text());guard=json.loads((EXP/'monitoring/demo_policy.json').read_text())
 mh=bundle_hash(EXP/'K_base/model');trials=[]
 origins=sorted(lake.labels[lake.labels.phase=='validation'].timestamp_ms.unique(),key=lambda x:sha(str(x)))
 for t in origins:
  t=int(t);anchors=lake.labels[lake.labels.timestamp_ms==t]
  frames,_=lake.project(anchors);services=frames['services'].copy();services['service_id']=services.id.str.split('@').str[0]
  stats=services.set_index('service_id');robust=statistics(lake,t,set(stats.index));stats=stats.join(robust)
  recent=lake.telemetry[(lake.telemetry.timestamp_ms>t-6*H)&(lake.telemetry.timestamp_ms<=t)&(lake.telemetry.available_at_ms<=t)&lake.telemetry.service_id.isin(stats.index)].copy()
  background=lake.telemetry[~lake.telemetry.telemetry_id.isin(recent.telemetry_id)]
  normal=recent.copy()
  for metric in METRICS:
   mu=normal.service_id.map(stats[metric+'_robust_median']);sd=normal.service_id.map(stats[metric+'_robust_scale'])
   normal[metric]=normal[metric].clip(lower=mu-sd,upper=mu+sd).clip(lower=0)
  sim=copy.copy(lake)
  def evaluate(rows,name):
   sim.telemetry=pd.concat([background,rows],ignore_index=True)
   f,_=sim.project(anchors);write_frames(f,out/'active_source');graph=graph_from(out/'active_source')
   torch.manual_seed(20261204);np.random.seed(20261204);random.seed(20261204)
   result=predict(trainer,graph,f,anchors,out,name);result['score']=apply_cal(result.score_raw,policy['calibration'])
   monitor,_=robust_score(f,robust);result=result.merge(monitor,on='row_id')
   return result,f
  baseline,_=evaluate(normal,'normal_'+str(t))
  def drift(service_ids,z):
   r=normal.copy();mask=r.service_id.isin(service_ids)&(r.timestamp_ms>t-3*H)
   for metric in METRICS[1:]:
    mu=r.loc[mask,'service_id'].map(stats[metric+'_robust_median']);sd=r.loc[mask,'service_id'].map(stats[metric+'_robust_scale'])
    r.loc[mask,metric]=mu+z*sd
    if metric=='error_rate':r[metric]=r[metric].clip(0,1)
    elif metric in ['cpu_percent','memory_percent']:r[metric]=r[metric].clip(0,100)
   return r
  broad,_=evaluate(drift(stats.index,2.7),'broad_'+str(t))
  merged=baseline[['row_id','score']].merge(broad,on='row_id',suffixes=('_normal',''))
  candidates=merged[(merged.score_normal<policy['threshold'])&(merged.score>=policy['threshold'])&(merged.monitor_score<guard['threshold_z'])].copy()
  candidates['selection_hash']=candidates.company_id.map(sha);candidates=candidates.sort_values('selection_hash')
  dump(out/'progress.json',{'origin':t,'screened':len(merged),'crossings':len(candidates),'trials':trials})
  print(json.dumps({'origin':t,'broad_crossings':len(candidates)}),flush=True)
  for co in candidates.company_id:
   service_ids=set(lake.routes(t,{co}).service_id)
   isolated,f=evaluate(drift(service_ids,2.7),'isolated_'+co+'_'+str(t));row=isolated[isolated.company_id==co].iloc[0]
   before=baseline[baseline.company_id==co].iloc[0]
   passed=bool(before.score<policy['threshold']<=row.score and row.monitor_score<guard['threshold_z'])
   trials.append({'customer':co,'origin':t,'before':float(before.score),'after':float(row.score),'monitor_score':float(row.monitor_score),'pass':passed})
   dump(out/'progress.json',{'origin':t,'trials':trials})
   if passed:
    chosen={'customer_id':co,'T':t,'services':sorted(service_ids),'z':2.7,'before':float(before.score),'after':float(row.score),'threshold':policy['threshold'],'monitor_score':float(row.monitor_score),'monitor_threshold':guard['threshold_z'],'model_sha256':mh,'selection':'validation origins and customers ordered by public-ID hash; first passing controlled sensitivity scenario; outcomes unused','type':'controlled synthetic receipt replacement in six-hour window','trials':trials}
    normal.to_parquet(out/'normal_receipts.parquet',index=False);drift(service_ids,2.7).to_parquet(out/'drift_receipts.parquet',index=False)
    chosen['guard']='max of ordinary mean/std z and robust median/1.4826MAD z';dump(EXP/'robust_candidate.json',chosen);print(json.dumps(chosen,indent=2),flush=True)
    assert bundle_hash(EXP/'K_base/model')==mh
    return
 dump(out/'no_crossing.json',{'trials':trials,'origins_checked':len(origins)})

if __name__=='__main__':main()
