"""Demo guard: both ordinary and robust historical deviations must stay <3."""
import numpy as np,pandas as pd
from data import H,METRICS
from monitoring import score_frames

def statistics(lake,t,services):
 h=lake.telemetry[lake.telemetry.service_id.isin(services)&(lake.telemetry.timestamp_ms>t-168*H)&(lake.telemetry.timestamp_ms<=t-6*H)&(lake.telemetry.available_at_ms<=t)]
 med=h.groupby('service_id')[METRICS].median();dev=h[['service_id',*METRICS]].copy()
 for m in METRICS:dev[m]=(dev[m]-dev.service_id.map(med[m])).abs()
 mad=dev.groupby('service_id')[METRICS].median()*1.4826
 out=pd.DataFrame(index=med.index)
 for m in METRICS:out[m+'_robust_median']=med[m];out[m+'_robust_scale']=mad[m].clip(lower=np.finfo(np.float64).eps)
 return out

def score(frames,stats):
 ordinary,s=score_frames(frames);s['service_id']=s.id.str.split('@').str[0]
 s=s.join(stats,on='service_id');m=frames['metrics'].merge(s[['id',*[x+suffix for x in METRICS for suffix in ['_robust_median','_robust_scale']]]],left_on='service_key',right_on='id',validate='many_to_one')
 cols=[]
 for metric in METRICS:
  col=metric+'_robust_z';m[col]=(m[metric]-m[metric+'_robust_median'])/m[metric+'_robust_scale']
  if metric=='request_count':m[col]=m[col].abs()
  cols.append(col)
 z=m.groupby('service_key')[cols].max();s=s.join(z,on='id')
 s['ordinary_monitor_score']=s.monitor_score;s['robust_monitor_score']=s[cols].max(axis=1).clip(lower=0);s['monitor_score']=s[['ordinary_monitor_score','robust_monitor_score']].max(axis=1)
 routes=frames['routes'][['customer_id','service_key']].drop_duplicates().merge(s[['id','monitor_score']],left_on='service_key',right_on='id',validate='many_to_one')
 return routes.groupby('customer_id').monitor_score.max().reset_index().rename(columns={'customer_id':'row_id'}),s
