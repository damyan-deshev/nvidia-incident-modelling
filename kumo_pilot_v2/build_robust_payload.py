import json
import pandas as pd
from data import EXP,DATA,dump
case=json.loads((EXP/'robust_candidate.json').read_text());co=case['customer_id']
tables={p.stem:pd.read_parquet(p) for p in (DATA/'tables').glob('*.parquet')}
routes=pd.read_parquet(EXP/'robust_demo/rising/K_base/topology.parquet')
company=tables['companies'][tables['companies'].company_id==co].iloc[0].to_dict()
payload={'case':case,'company':company,'dataset':{'customers':len(tables['companies']),'applications':len(tables['applications']),'services':len(tables['services']),'infrastructure':len(tables['hosts']),'days':90},'training':{'customers':2048,'anchors':90112,'positives':942,'gradient_training_positives':802},'routes':routes.to_dict('records'),'services':tables['services'][tables['services'].service_id.isin(routes.service_id)].to_dict('records'),'applications':tables['applications'][tables['applications'].app_id.isin(routes.app_id)].to_dict('records'),'hosts':tables['hosts'][tables['hosts'].host_id.isin(routes.host_id)].to_dict('records'),'arms':{}}
for arm in ['K_base','K_plus_chronos']:
 item={}
 for name in ['policy','evaluation']:
  p=EXP/arm/(name+'.json')
  if p.exists():item[name]=json.loads(p.read_text())
 item['scenarios']={}
 for kind in ['rising','benign']:
  root=EXP/'robust_demo'/kind/arm;p=root/'trace.json'
  if not p.exists():continue
  trace=json.loads(p.read_text());stages=[]
  for row in trace:
   fp=root/f"stage{row['stage']}_services.parquet"
   if fp.exists():row['services']=pd.read_parquet(fp).to_dict('records')
   stages.append(row)
  item['scenarios'][kind]=stages
 item['ready']=all(len(item['scenarios'].get(kind,[]))==16 and (EXP/'robust_demo'/kind/arm/'frames/stage15').exists() for kind in ['rising','benign'])
 item['neighborhood_comparison']=[]
 if item['ready']:
  for stage in range(16):
   rp=EXP/'robust_demo/rising'/arm;bp=EXP/'robust_demo/benign'/arm
   x=pd.read_parquet(rp/f'stage{stage}_all_customers.parquet')[['row_id','score']]
   y=pd.read_parquet(bp/f'stage{stage}_all_customers.parquet')[['row_id','score']]
   d=x.merge(y,on='row_id',suffixes=('_rising','_benign'),validate='one_to_one');d['delta']=d.score_rising-d.score_benign
   rr=pd.read_parquet(rp/'frames'/f'stage{stage}'/'routes.parquet')
   linked=set(rr.loc[rr.service_key.str.split('@').str[0].isin(case['services']),'customer_id'])
   connected=d[d.row_id.isin(linked)];other=d[~d.row_id.isin(linked)]
   item['neighborhood_comparison'].append({'connected':len(connected),'connected_changed':int((connected.delta.abs()>1e-6).sum()),'connected_mean_delta':float(connected.delta.mean()),'others':len(other),'others_unchanged':int((other.delta.abs()<=1e-6).sum()),'others_max_delta':float(other.delta.abs().max())})
 payload['arms'][arm]=item
comparison=json.loads((EXP/'paired_comparison.json').read_text())
payload['test_comparison']={
 'rows':comparison['paired_rows'],
 'incident_families':comparison['independent_incident_families'],
 'graph_nodes':sum(v[0] for v in json.loads((EXP/'K_base/acceptance.json').read_text())['training_encoder_counts'].values()),
 'models':[x for x in comparison['equal_workload'] if x['phase']=='test'],
 'mean_chronos_delta_AP':comparison['mean_delta_AP_across_seeds'],
}
dump(EXP/'demo_payload.json',payload)
