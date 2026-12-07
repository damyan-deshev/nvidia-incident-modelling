"""Point-in-time relational projection. Released data are only read."""
from pathlib import Path
import hashlib, json
import numpy as np
import pandas as pd
import duckdb
ROOT=Path(__file__).resolve().parents[1]
EXP=Path(__file__).resolve().parent
DATA=ROOT/'incident_synth/output/full/data'
H=3600000; DAY=24*H
CONFIG=json.loads((EXP/'design.json').read_text())
START=1785542400000
METRICS=['request_count','error_rate','latency_p95_ms','cpu_percent','memory_percent']

def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def append_receipts(source, extra):
 # Preserve the source schema before concatenation. Otherwise even a rejected
 # future float64 row can promote historical float32 inputs and change stats.
 extra=extra.copy()
 for col in source.columns.intersection(extra.columns):
  extra[col]=extra[col].astype(source[col].dtype)
 return pd.concat([source,extra],ignore_index=True)
def dump(p,obj):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(obj,indent=2,default=str,allow_nan=False)+'\n');tmp.replace(p)
def active(df,t):
 return df[(df.available_at_ms<=t)&(df.valid_from_ms<=t)&(df.valid_to_ms.isna()|(t<df.valid_to_ms)|(t<df.valid_to_known_at_ms))].copy()
def fingerprint(frames):
 h=hashlib.sha256()
 for n,d in sorted(frames.items()):
  h.update(n.encode());h.update(d.to_json(orient='split',double_precision=15).encode())
 return h.hexdigest()
class Lake:
 def __init__(self):
  self.tables={p.stem:pd.read_parquet(p) for p in (DATA/'tables').glob('*.parquet')}
  ids=sorted(self.tables['companies'].company_id,key=lambda x:sha(x+CONFIG['cohort_hash_salt']))[:CONFIG['cohort_n']]
  self.ids=ids
  cache=EXP/'prepared';cache.mkdir(exist_ok=True)
  with duckdb.connect() as con:
   con.execute('SET threads=4')
   cohort=pd.DataFrame({'company_id':ids});con.register('cohort',cohort)
   self.labels=con.execute(f"SELECT l.* FROM read_parquet('{DATA}/labels/customer_day.parquet') l JOIN cohort USING(company_id)").df()
  self.labels['phase']=np.where(self.labels.timestamp_ms<START+54*DAY,'train',np.where(self.labels.timestamp_ms<START+72*DAY,'validation','test'))
  self.labels['family_separated']=self.labels.split!='purged'
  # Whole cohorts mature at the deployment boundary, for either label sign.
  self.labels=self.labels[((self.labels.phase=='train')&(self.labels.split=='train')&(self.labels.horizon_end_ms+72*H<=START+54*DAY))|((self.labels.phase=='validation')&(self.labels.split=='validation')&(self.labels.horizon_end_ms+72*H<=START+72*DAY))|(self.labels.phase=='test')].sort_values(['timestamp_ms','company_id']).reset_index(drop=True)
  self.labels.to_parquet(cache/'anchors.parquet',index=False)
  services=set()
  for t,g in self.labels.groupby('timestamp_ms'):
   services.update(self.routes(int(t),set(g.company_id)).service_id)
  self.service_ids=sorted(services)
  signature=sha(json.dumps({'ids':ids,'services':self.service_ids,'version':CONFIG['version']},sort_keys=True))
  if not (cache/'telemetry.parquet').exists() or not (cache/'signature.txt').exists() or (cache/'signature.txt').read_text()!=signature:
   with duckdb.connect() as con:
    con.execute('SET threads=4');chosen=pd.DataFrame({'service_id':self.service_ids});con.register('chosen',chosen)
    con.execute(f"COPY (SELECT m.* FROM read_parquet('{DATA}/telemetry/day=*/metrics.parquet') m JOIN chosen USING(service_id) ORDER BY service_id,timestamp_ms) TO '{cache}/telemetry.parquet' (FORMAT PARQUET, COMPRESSION ZSTD)")
   (cache/'signature.txt').write_text(signature)
  self.telemetry=pd.read_parquet(cache/'telemetry.parquet')
  self.impacts=pd.read_parquet(DATA/'outcomes/customer_impacts.parquet')
  dump(cache/'cohort.json',{'ids':ids,'services':self.service_ids,'signature':signature,'splits':{n:{'rows':len(g),'positive':int(g.target.sum())} for n,g in self.labels.groupby('phase')}})
 def routes(self,t,ids):
  ca=active(self.tables['customer_app_history'],t);ca=ca[ca.company_id.isin(ids)]
  ass=active(self.tables['app_service_history'],t)
  d=ca[['company_id','app_id','usage_weight','resilience']].merge(ass[['app_id','service_id']],on='app_id')
  d['is_upstream']=False
  dep=active(self.tables['service_dependencies'],t)
  u=d.merge(dep[['source_service_id','target_service_id']],left_on='service_id',right_on='source_service_id').drop(columns=['service_id','source_service_id']).rename(columns={'target_service_id':'service_id'})
  u['is_upstream']=True
  r=pd.concat([d,u],ignore_index=True).drop_duplicates(['company_id','app_id','service_id','is_upstream'])
  sh=active(self.tables['service_host_history'],t)
  r=r.merge(sh[['service_id','host_id']],on='service_id',how='left')
  return r.sort_values(['company_id','app_id','service_id','is_upstream','host_id']).reset_index(drop=True)
 def project(self,anchors,withheld=(),extra_metrics=None,extra_changes=None,forecasts=None):
  parts={n:[] for n in ['customers','routes','applications','services','infrastructure','metrics','changes']}
  if forecasts is not None:parts['forecasts']=[]
  audit=[]
  metrics=self.telemetry
  changes=self.tables['changes']
  if extra_metrics is not None:metrics=append_receipts(metrics,extra_metrics)
  if extra_changes is not None:changes=pd.concat([changes,extra_changes],ignore_index=True)
  for t,g in anchors.groupby('timestamp_ms'):
   t=int(t); suffix='@'+str(t);r=self.routes(t,set(g.company_id));sids=set(r.service_id)
   c=g[['row_id','company_id']].merge(self.tables['companies'][['company_id','industry','region','tier','annual_revenue_usd','employee_count']],on='company_id')
   c=c.drop(columns='company_id').rename(columns={'row_id':'id'});c['target']=False
   parts['customers'].append(c)
   cr=dict(zip(g.company_id,g.row_id))
   rp=r.assign(customer_id=r.company_id.map(cr),application_id=r.app_id+suffix,service_key=r.service_id+suffix,infra_id=r.host_id+suffix)
   rp['id']=[sha('|'.join(map(str,row)))[:32]+suffix for row in r.itertuples(index=False,name=None)]
   parts['routes'].append(rp[['id','customer_id','application_id','service_key','infra_id','usage_weight','resilience','is_upstream']])
   a=self.tables['applications'];a=a[a.app_id.isin(r.app_id)].copy();a['id']=a.app_id+suffix
   parts['applications'].append(a[['id','app_type','business_criticality']])
   s=self.tables['services'];s=s[s.service_id.isin(sids)].copy();s['id']=s.service_id+suffix
   m=metrics[metrics.service_id.isin(sids)&(metrics.timestamp_ms>t-6*H)&(metrics.timestamp_ms<=t)&(metrics.available_at_ms<=t)&~metrics.telemetry_id.isin(withheld)].copy()
   s['observed_hours']=s.service_id.map(m.groupby('service_id').size()).fillna(0).astype(float)
   for metric in METRICS:s[metric+'_observed']=s.service_id.map(m.groupby('service_id')[metric].count()).fillna(0).astype(float)
   history=metrics[metrics.service_id.isin(sids)&(metrics.timestamp_ms>t-168*H)&(metrics.timestamp_ms<=t-6*H)&(metrics.available_at_ms<=t)&~metrics.telemetry_id.isin(withheld)]
   means=history.groupby('service_id')[METRICS].mean();stds=history.groupby('service_id')[METRICS].std()
   recent=m.groupby('service_id')[METRICS].max()
   late=m[m.timestamp_ms>t-3*H].groupby('service_id')[METRICS].mean()
   early=m[m.timestamp_ms<=t-3*H].groupby('service_id')[METRICS].mean()
   context_cols=[]
   for metric,floor in zip(METRICS,[1.,.0001,1.,1.,1.]):
    mu=s.service_id.map(means[metric]);sd=s.service_id.map(stds[metric]).clip(lower=floor)
    vals={'history_mean':mu,'history_std':sd,'recent_max_z':(s.service_id.map(recent[metric])-mu)/sd,'trend_z':(s.service_id.map(late[metric])-s.service_id.map(early[metric]))/sd}
    for key,value in vals.items():
     col=metric+'_'+key;s[col]=value;context_cols.append(col)
   parts['services'].append(s[['id','technology','region','tier','observed_hours',*[x+'_observed' for x in METRICS],*context_cols]])
   h=self.tables['hosts'];h=h[h.host_id.isin(r.host_id)].copy();h['id']=h.host_id+suffix
   parts['infrastructure'].append(h[['id','region','cloud','cpu_cores','memory_gib']])
   m['id']=m.telemetry_id+suffix;m['service_key']=m.service_id+suffix;m['age_hours']=(t-m.timestamp_ms)/H;m['delay_hours']=(m.available_at_ms-m.timestamp_ms)/H
   parts['metrics'].append(m[['id','service_key','age_hours','delay_hours',*METRICS]])
   ch=changes[changes.service_id.isin(sids)&~changes.change_id.isin(withheld)]
   ex=ch[(ch.executed_ms>t-24*H)&(ch.executed_ms<=t)&(ch.available_at_ms<=t)].copy()
   pl=ch[(ch.announced_ms<=t)&(ch.planned_start_ms>t)&(ch.planned_start_ms<=t+24*H)].copy()
   ex['kind']='executed';ex['age_hours']=(t-ex.executed_ms)/H
   pl['kind']='announced';pl['age_hours']=(t-pl.planned_start_ms)/H
   ch=pd.concat([ex,pl]);ch['id']=ch.change_id+':'+ch.kind+suffix;ch['service_key']=ch.service_id+suffix
   parts['changes'].append(ch[['id','service_key','kind','age_hours','change_type','risk_class','rollout_fraction']])
   if forecasts is not None:
    f=forecasts[(forecasts.origin_ms==t)&forecasts.service_id.isin(sids)].copy()
    if len(f)!=len(sids): raise ValueError(f'Forecast coverage {len(f)}/{len(sids)} at {t}')
    f['id']=f.service_id+suffix;f['service_key']=f['id']
    parts['forecasts'].append(f[['id','service_key',*CONFIG['augmented_feature_allowlist']]])
   audit.append({'T':t,'customers':len(c),'routes':len(r),'services':len(s),'metric_rows':len(m),'metric_max_available':int(m.available_at_ms.max()) if len(m) else None,'executed':len(ex),'announced':len(pl)})
  result={n:pd.concat(rows,ignore_index=True).sort_values('id').reset_index(drop=True) for n,rows in parts.items()}
  for n,d in result.items():
   assert d.id.is_unique,n
   for col in d.select_dtypes(include=['int32','uint32']).columns:d[col]=d[col].astype('int64')
  assert all(x['metric_max_available'] is None or x['metric_max_available']<=x['T'] for x in audit)
  return result,audit

def write_frames(frames,path):
 path=Path(path);path.mkdir(parents=True,exist_ok=True)
 for n,d in frames.items():d.to_parquet(path/(n+'.parquet'),index=False)

if __name__=='__main__':
 l=Lake();print((EXP/'prepared/cohort.json').read_text())
 for phase in ['train','validation','test']:
  frames,audit=l.project(l.labels[l.labels.phase==phase]);write_frames(frames,EXP/'prepared'/phase)
  dump(EXP/'prepared'/f'{phase}_audit.json',{'fingerprint':fingerprint(frames),'audit':audit,'tables':{n:len(d) for n,d in frames.items()}})
  print(phase,{n:len(d) for n,d in frames.items()},flush=True)
