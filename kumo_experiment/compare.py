"""Paired customer evaluation, temporal-family block bootstrap, forecast costs."""
import json,hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score,brier_score_loss
from data import EXP,H,DAY,Lake,dump

def main():
 l=Lake();base=pd.read_parquet(EXP/'K_base/test_predictions.parquet');plus=pd.read_parquet(EXP/'K_plus_chronos/test_predictions.parquet')
 merged=base.merge(plus,on='row_id',suffixes=('_base','_plus'),validate='one_to_one')
 for col in ['company_id','timestamp_ms','target','horizon_end_ms','split']:
  assert (merged[col+'_base']==merged[col+'_plus']).all(),col
 for phase in ['validation','test']:
  x=pd.read_parquet(EXP/f'K_base/{phase}_predictions.parquet');y=pd.read_parquet(EXP/f'K_plus_chronos/{phase}_predictions.parquet')
  assert set(x.row_id)==set(y.row_id)
 assert json.loads((EXP/'K_base/plan.json').read_text())==json.loads((EXP/'K_plus_chronos/plan.json').read_text())
 days=sorted(base.timestamp_ms.unique());parent={int(x):int(x) for x in days}
 def root(x):
  while parent[x]!=x:x=parent[x]
  return x
 links=base[['company_id','timestamp_ms','horizon_end_ms']].merge(l.impacts[['company_id','incident_id','onset_ms']],on='company_id')
 links=links[(links.onset_ms>links.timestamp_ms)&(links.onset_ms<=links.horizon_end_ms)]
 # Consecutive two-day blocks preserve ordinary traffic; union blocks when an
 # incident family appears in multiple blocks. Resample these paired units.
 for i in range(0,len(days)-1,2):parent[root(int(days[i+1]))]=root(int(days[i]))
 for _,g in links.groupby('incident_id'):
  ds=[int(x) for x in g.timestamp_ms.unique()]
  for x in ds[1:]:parent[root(x)]=root(ds[0])
 clusters={}
 for day in days:clusters.setdefault(root(int(day)),[]).append(int(day))
 arrays=[np.flatnonzero(merged.timestamp_ms_base.isin(ds).to_numpy()) for ds in clusters.values()]
 rng=np.random.default_rng(20261204);samples=[]
 for _ in range(1000):
  ix=np.concatenate([arrays[i] for i in rng.integers(0,len(arrays),len(arrays))]);d=merged.iloc[ix];y=d.target_base
  if y.nunique()!=2:continue
  samples.append([average_precision_score(y,d.score_plus)-average_precision_score(y,d.score_base),brier_score_loss(y,d.score_plus)-brier_score_loss(y,d.score_base)])
 bootstrap=np.asarray(samples);bands=np.quantile(bootstrap,[.025,.5,.975],axis=0)
 report={'paired_rows':len(merged),'prevalence':float(base.target.mean()),'independent_incident_families':links.incident_id.nunique(),'bootstrap':{'method':'paired two-day calendar blocks merged across shared incident families','clusters':list(clusters.values()),'samples':len(samples),'delta_AP_95pct':bands[:,0].tolist(),'delta_Brier_95pct':bands[:,1].tolist()},'arms':{}}
 for arm in ['K_base','K_plus_chronos']:report['arms'][arm]=json.loads((EXP/arm/'evaluation.json').read_text())['test']
 report['delta_AP']=report['arms']['K_plus_chronos']['average_precision']-report['arms']['K_base']['average_precision']
 report['delta_Brier']=report['arms']['K_plus_chronos']['brier']-report['arms']['K_base']['brier']
 report['training_costs']={arm:json.loads((EXP/arm/'fit.json').read_text()) for arm in ['K_base','K_plus_chronos']}
 obs=pd.read_parquet(EXP/'chronos/observations.parquet');manifests=[json.loads((EXP/'chronos/cache'/key/'manifest.json').read_text()) for key in obs.cache_key.unique()]
 assert len(manifests)==77
 assert set(obs.origin_ms)==set(l.labels.timestamp_ms)
 assert all(m['input_max_available_at_ms']<=m['origin_ms'] for m in manifests)
 assert all(m['settings']['dtype']=='float16' for m in manifests)
 lat=np.array([m['generation_seconds'] for m in manifests]);rss=[]
 for m in manifests:
  # The first Linux run recorded native ru_maxrss in a field named bytes.
  rss.append(m['peak_process_rss_bytes'] if 'native_rss_unit' in m else m['peak_process_rss_bytes']*1024)
 report['forecast_costs']={'origins':len(manifests),'service_origins':len(obs),'variates':5,'total_seconds':float(lat.sum()),'median_origin_seconds':float(np.median(lat)),'p95_origin_seconds':float(np.quantile(lat,.95)),'peak_process_rss_bytes':max(rss),'cache_bytes':sum(p.stat().st_size for key in obs.cache_key.unique() for p in (EXP/'chronos/cache'/key).rglob('*') if p.is_file()),'model_bytes':sum(p.stat().st_size for p in (EXP/'chronos/model').glob('*') if p.is_file()),'raw_invalid_fraction':{k:float(np.mean([m['invalid_raw_fraction'][k] for m in manifests])) for k in ['steps','max','sum']}}
 report['forecast_coverage']={'all_required_service_origins':True,'finite_feature_rows':bool(np.isfinite(obs.filter(regex='^fc_').to_numpy()).all()),'origin_and_availability_checks':True}
 report['all_calendar_test']=True;report['seed_count']=1;report['identical_model_plans']=True
 dump(EXP/'paired_comparison.json',report);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
