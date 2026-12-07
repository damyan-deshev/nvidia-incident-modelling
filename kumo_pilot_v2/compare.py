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
 # Compare actual trained settings. The first baseline plan offered several
 # schedulers; its realized scheduler is pinned for every subsequent model.
 checked=[]
 for suffix in ['', '_seed20261205', '_seed20261206']:
  configs=[json.loads((EXP/(arm+suffix)/'model/model/config.json').read_text()) for arm in ['K_base','K_plus_chronos']]
  for field in ['optimizer','optimizer_kwargs','lr_scheduler','lr_scheduler_kwargs','early_stopping_kwargs','max_epochs','max_steps_per_epoch','loader_kwargs','random_state_seed','head']:
   assert configs[0][field]==configs[1][field],(suffix,field)
  for field in ['channels','num_mp_layers','num_pre_mp_layers','aggr','dropout','act','norm']:
   assert configs[0]['model'][field]==configs[1]['model'][field],(suffix,field)
  inputs=[json.loads((EXP/(arm+suffix)/'training_input.json').read_text()) for arm in ['K_base','K_plus_chronos']]
  assert inputs[0]['hash']==inputs[1]['common_input_hash'],suffix
  assert pd.read_parquet(EXP/('K_base'+suffix)/'supervision/training.parquet').equals(pd.read_parquet(EXP/('K_plus_chronos'+suffix)/'supervision/training.parquet'))
  for n in ['customers','routes','services','applications','infrastructure','changes','metrics']:
   assert pd.read_parquet(EXP/('K_base'+suffix)/'active_source'/(n+'.parquet')).equals(pd.read_parquet(EXP/('K_plus_chronos'+suffix)/'active_source'/(n+'.parquet')))
  checked.append(suffix or 'canonical')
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
 report['forecast_costs']['gpu_peak_allocated_bytes']=max(m.get('gpu_peak_allocated_bytes') or 0 for m in manifests)
 report['forecast_costs']['gpu_peak_reserved_bytes']=max(m.get('gpu_peak_reserved_bytes') or 0 for m in manifests)
 report['forecast_coverage']={'all_required_service_origins':True,'finite_feature_rows':bool(np.isfinite(obs.filter(regex='^fc_').to_numpy()).all()),'origin_and_availability_checks':True}
 report['all_calendar_test']=True;report['seed_count']=3;report['matched_realized_hyperparameters']=checked
 report['seeds']=[]
 for suffix,seed in [('',20261204),('_seed20261205',20261205),('_seed20261206',20261206)]:
  pair={arm:json.loads((EXP/(arm+suffix)/'evaluation.json').read_text())['test'] for arm in ['K_base','K_plus_chronos']}
  report['seeds'].append({'seed':seed,'arms':pair,'delta_AP':pair['K_plus_chronos']['average_precision']-pair['K_base']['average_precision'],'delta_Brier':pair['K_plus_chronos']['brier']-pair['K_base']['brier']})
 report['mean_delta_AP_across_seeds']=float(np.mean([x['delta_AP'] for x in report['seeds']]))
 # Publish a workload frontier without choosing a new threshold on test.
 monitor=pd.read_parquet(EXP/'monitoring/robust_predictions.parquet')
 frontier=[];guard={}
 for phase in ['validation','test']:
  sources={'Monitoring':monitor[monitor.phase==phase].rename(columns={'monitor_score':'score'})}
  sources.update({arm:pd.read_parquet(EXP/arm/(phase+'_predictions.parquet')) for arm in ['K_base','K_plus_chronos']})
  for name,df in sources.items():
   for fraction in [.0025,.005,.01,.02,.05,.1]:
    chosen=[]
    for _,g in df.groupby('timestamp_ms'):
     chosen.extend(g.assign(tie=g.row_id.map(lambda x:hashlib.sha256(x.encode()).hexdigest())).sort_values(['score','tie'],ascending=[False,True]).head(int(np.ceil(len(g)*fraction))).row_id)
    hits=df[df.row_id.isin(chosen)];families=hits[['company_id','timestamp_ms','horizon_end_ms']].merge(l.impacts[['company_id','incident_id','onset_ms']],on='company_id')
    families=families[(families.onset_ms>families.timestamp_ms)&(families.onset_ms<=families.horizon_end_ms)]
    frontier.append({'phase':phase,'model':name,'daily_fraction':fraction,'alerts':len(hits),'true_alerts':int(hits.target.sum()),'precision':float(hits.target.mean()),'recall':float(hits.target.sum()/df.target.sum()),'incident_families_hit':int(families.incident_id.nunique())})
  d=sources['Monitoring'];alert=d.score>=3
  guard[phase]={'threshold_z':3,'alerts':int(alert.sum()),'true_alerts':int(d.loc[alert,'target'].sum()),'precision':float(d.loc[alert,'target'].mean()),'recall':float(d.loc[alert,'target'].sum()/d.target.sum())}
 pd.DataFrame(frontier).to_csv(EXP/'workload_frontier.csv',index=False)
 report['equal_workload']= [x for x in frontier if x['daily_fraction']==.01]
 report['strict_monitoring_guard']=guard
 report['monitoring_AP']=float(average_precision_score(monitor.loc[monitor.phase=='test','target'],monitor.loc[monitor.phase=='test','monitor_score']))
 dump(EXP/'paired_comparison.json',report);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
