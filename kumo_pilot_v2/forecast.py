"""Pinned Chronos-3 rolling-origin numerical forecasts and durable cache."""
import argparse,hashlib,json,time,resource,sys
from datetime import datetime,timezone
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from data import Lake,EXP,CONFIG,H,METRICS,sha,dump,append_receipts
MODEL_REV='82143e8cca0640097599f53020829e66423e1f20'
QUANTILES=[.1,.5,.9]
SETTINGS={'model':'amazon/chronos-3-base','revision':MODEL_REV,'package':'3.0.0','context':168,'horizon':24,'quantiles':QUANTILES,'cross_learning':False,'batch_size':512,'symmetric_averaging':False,'context_upsampling':False,'trend_differencing':False,'snap_integers':False,'clip_nonnegative':False,'nan_context_fallback':None,'dtype':'float32','features':'native max q10/q50/q90 for five metrics; request native sum q10/q50/q90; input coverage','version':1}

def postprocess(a,aggregation=None):
 a=a.copy();hi=[np.inf,1, np.inf,100,100]
 if aggregation=='sum':hi=[np.inf,24,np.inf,2400,2400]
 for j,limit in enumerate(hi):a[:,j]=np.clip(a[:,j],0,limit)
 return a
class Forecaster:
 def __init__(self,device='cpu',dtype='float32',cache_only=False):
  self.device=device;self.dtype=dtype;self.pipeline=None;self.cache_only=cache_only
  self.settings={**SETTINGS,'dtype':dtype}
  self.root=EXP/'chronos';self.cache=self.root/'cache';self.cache.mkdir(parents=True,exist_ok=True)
 def load(self):
  if self.pipeline is None:
   from chronos import Chronos3Pipeline
   torch.set_num_threads(6)
   start=time.monotonic()
   self.pipeline=Chronos3Pipeline.from_pretrained(str(self.root/'model'),device_map=self.device,dtype=getattr(torch,self.dtype))
   dump(self.root/'runtime.json',{'device':self.device,'torch':torch.__version__,'load_seconds':time.monotonic()-start,'model_revision':MODEL_REV})
 def context(self,lake,t,ids,withheld=(),extra_metrics=None):
  services=sorted(set(lake.routes(t,ids).service_id))
  m=lake.telemetry
  if extra_metrics is not None:m=append_receipts(m,extra_metrics)
  m=m[m.service_id.isin(services)&(m.timestamp_ms>t-168*H)&(m.timestamp_ms<=t)&(m.available_at_ms<=t)&~m.telemetry_id.isin(withheld)].sort_values(['service_id','timestamp_ms','telemetry_id'])
  assert not m.duplicated(['service_id','timestamp_ms']).any()
  grid_end=(int(t)//H)*H
  grid=pd.MultiIndex.from_product([services,np.arange(grid_end-167*H,grid_end+1,H)],names=['service_id','timestamp_ms'])
  values=m.set_index(['service_id','timestamp_ms'])[METRICS].reindex(grid)
  ctx=values.to_numpy(np.float32).reshape(len(services),168,5).transpose(0,2,1).copy()
  source_hash=sha(m[['telemetry_id','timestamp_ms','available_at_ms',*METRICS]].to_json(orient='split',double_precision=15))
  manifest={'services':services,'origin_ms':int(t),'input_cutoff_ms':int(t),'source_hash':source_hash,'input_max_available_at_ms':int(m.available_at_ms.max()),'receipts':len(m),'context_sha256':hashlib.sha256(ctx.tobytes()).hexdigest(),'settings':self.settings}
  if int(t)%H:manifest.update(context_grid_end_ms=grid_end,forecast_first_interval_end_ms=grid_end+H,forecast_last_interval_end_ms=grid_end+24*H)
  return services,ctx,manifest,m
 def origin(self,lake,t,ids,withheld=(),extra_metrics=None,mode='backtest'):
  services,ctx,manifest,m=self.context(lake,t,ids,withheld,extra_metrics)
  key=sha(json.dumps(manifest,sort_keys=True));dest=self.cache/key
  if (dest/'observations.parquet').exists() and (dest/'manifest.json').exists():return pd.read_parquet(dest/'observations.parquet'),dest
  if self.cache_only:raise FileNotFoundError(f'Missing exact Strix forecast cache {key}; run --forecast-only on Strix for these receipts and sync chronos/cache')
  self.load();dest.mkdir(exist_ok=True)
  start=time.monotonic();generated=datetime.now(timezone.utc).isoformat();out={}
  kw={k:SETTINGS[k] for k in ['cross_learning','batch_size','symmetric_averaging','context_upsampling','trend_differencing','snap_integers','clip_nonnegative','nan_context_fallback']}
  from native_outputs import native_outputs
  out=native_outputs(self.pipeline,ctx,QUANTILES,kw)
  seconds=time.monotonic()-start
  for name,arr in out.items():
   assert arr.shape==(len(services),5,24 if name=='steps' else 1,3),(name,arr.shape)
   assert np.isfinite(arr).all(),name
  np.savez_compressed(dest/'forecasts.npz',**out)
  np.savez_compressed(dest/'inputs.npz',context=ctx)
  m[['telemetry_id','service_id','timestamp_ms','available_at_ms']].to_parquet(dest/'source_receipts.parquet',index=False)
  rows=[];clipped={n:postprocess(a,n if n!='steps' else None) for n,a in out.items()}
  max_availability=m.groupby('service_id').available_at_ms.max()
  for i,sid in enumerate(services):
   row={'service_id':sid,'origin_ms':int(t),'cache_key':key,'input_max_available_at_ms':int(max_availability.loc[sid])}
   for j,metric in enumerate(METRICS):
    for qi,qn in enumerate(['q10','q50','q90']):row[f'fc_{metric}_max_{qn}']=float(clipped['max'][i,j,0,qi])
    row[f'fc_{metric}_coverage']=float(np.isfinite(ctx[i,j]).mean())
   for qi,qn in enumerate(['q10','q50','q90']):row[f'fc_request_count_sum_{qn}']=float(clipped['sum'][i,0,0,qi])
   rows.append(row)
  observations=pd.DataFrame(rows);observations.to_parquet(dest/'observations.parquet',index=False)
  manifest.update({'execution_path':'native_multi_output_observer_v1','cache_key':key,'generated_at':generated,'generation_seconds':seconds,'mode':mode,'device':self.device,'series_count':len(services)*5,'peak_process_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024),'peak_rss_native':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'native_rss_unit':'bytes' if sys.platform=='darwin' else 'KiB','mps_allocated_bytes':torch.mps.current_allocated_memory() if self.device=='mps' else None,'gpu_peak_allocated_bytes':torch.cuda.max_memory_allocated() if self.device=='cuda' else None,'gpu_peak_reserved_bytes':torch.cuda.max_memory_reserved() if self.device=='cuda' else None,'invalid_raw_fraction':{n:float(np.mean(out[n]!=clipped[n])) for n in out},'simulated_availability':'origin T after as-of numerical inference; measured wall latency logged separately'})
  dump(dest/'manifest.json',manifest);print(json.dumps({'origin':t,'services':len(services),'seconds':seconds,'cache':key}),flush=True)
  return observations,dest

def evaluate(lake,paths,output_dir=None):
 output_dir=Path(output_dir) if output_dir is not None else EXP/'chronos';output_dir.mkdir(parents=True,exist_ok=True)
 stats=[];all_errors={}
 for path in paths:
  meta=json.loads((path/'manifest.json').read_text());t=meta['origin_ms'];services=meta['services'];fc=np.load(path/'forecasts.npz');ctx=np.load(path/'inputs.npz')['context']
  grid=pd.MultiIndex.from_product([services,np.arange(t+H,t+25*H,H)],names=['service_id','timestamp_ms'])
  truth=lake.telemetry.set_index(['service_id','timestamp_ms'])[METRICS].reindex(grid).to_numpy(np.float32).reshape(len(services),24,5).transpose(0,2,1)
  naive=pd.DataFrame(ctx.reshape(-1,168).T).ffill().iloc[-1].to_numpy().reshape(len(services),5)
  seasonal=ctx[:,:,-24:].copy();seasonal=np.where(np.isfinite(seasonal),seasonal,naive[:,:,None])
  phase='train' if t<1785542400000+54*24*H else ('validation' if t<1785542400000+72*24*H else 'test')
  for j,metric in enumerate(METRICS):
   actual=truth[:,j];valid=np.isfinite(actual)
   pred=postprocess(fc['steps'])[:,j]
   pmax=postprocess(fc['max'],'max')[:,j,0]
   for name,p in [('chronos',pred),('last_value',np.repeat(naive[:,j,None,None],24,axis=1).repeat(3,axis=2)),('seasonal_24h',np.repeat(seasonal[:,j,:,None],3,axis=2))]:
    err=actual-p[:,:,1];diff=actual[:,:,None]-p
    all_errors.setdefault((phase,metric,name),[]).append(err[valid].copy())
    pinball=np.maximum(np.asarray(QUANTILES)*diff,(np.asarray(QUANTILES)-1)*diff)
    row={'origin_ms':t,'phase':phase,'metric':metric,'model':name,'observations':int(valid.sum()),'missing_truth':int((~valid).sum()),'mae':float(np.nanmean(abs(err))),'median_absolute_error':float(np.nanmedian(abs(err))),'rmse':float(np.sqrt(np.nanmean(err**2))),'pinball':float(np.nanmean(pinball)),'coverage80':float(np.mean(((actual>=p[:,:,0])&(actual<=p[:,:,2]))[valid]))}
    complete=valid.all(axis=1)
    if name=='chronos' and complete.any():
     actualmax=actual[complete].max(axis=1);delta=actualmax[:,None]-pmax[complete];loss=np.maximum(np.asarray(QUANTILES)*delta,(np.asarray(QUANTILES)-1)*delta)
     row.update({'horizon_max_mae':float(abs(actualmax-pmax[complete,1]).mean()),'horizon_max_pinball':float(loss.mean()),'horizon_max_coverage80':float(((actualmax>=pmax[complete,0])&(actualmax<=pmax[complete,2])).mean()),'complete_horizons':int(complete.sum())})
    stats.append(row)
 d=pd.DataFrame(stats);d.to_parquet(output_dir/'forecast_metrics_by_origin.parquet',index=False)
 summary=d.groupby(['phase','metric','model'])[['mae','median_absolute_error','rmse','pinball','coverage80','horizon_max_mae','horizon_max_pinball','horizon_max_coverage80']].mean().reset_index()
 for idx,row in summary.iterrows():
  values=np.concatenate(all_errors[(row.phase,row.metric,row.model)])
  summary.loc[idx,'mae']=float(np.mean(abs(values)))
  summary.loc[idx,'median_absolute_error']=float(np.median(abs(values)))
  summary.loc[idx,'rmse']=float(np.sqrt(np.mean(values**2)))
 summary.to_csv(output_dir/'forecast_metrics.csv',index=False)
 dump(output_dir/'evaluation.json',json.loads(summary.to_json(orient='records')))

def main():
 p=argparse.ArgumentParser();p.add_argument('--device',default='mps');p.add_argument('--limit',type=int);p.add_argument('--dtype',default='float32');a=p.parse_args()
 l=Lake();f=Forecaster(a.device,a.dtype);results=[];paths=[]
 output_dir=EXP/'chronos' if a.limit is None else EXP/'chronos/diagnostics'/f'limited-{a.limit}-{a.device}-{a.dtype}'
 output_dir.mkdir(parents=True,exist_ok=True);dump(output_dir/'settings.json',f.settings)
 groups=list(l.labels.groupby('timestamp_ms'))
 for t,anchors in groups[:a.limit]:
  o,path=f.origin(l,int(t),set(anchors.company_id));results.append(o);paths.append(path)
  dump(output_dir/'progress.json',{'completed':len(results),'total':len(groups),'last_origin':int(t),'paths':[str(x) for x in paths]})
 pd.concat(results,ignore_index=True).to_parquet(output_dir/'observations.parquet',index=False)
 evaluate(l,paths,output_dir)
if __name__=='__main__':main()
