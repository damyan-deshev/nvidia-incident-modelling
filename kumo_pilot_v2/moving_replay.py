"""Moving-clock controlled receipt simulation, scored by a frozen Kumo model."""
import argparse,copy,json,time
import numpy as np
import pandas as pd
from data import Lake,EXP,H,DAY,METRICS,sha,dump,write_frames,fingerprint
from monitoring import score_frames

def run(arm='K_base',control=False,forecast_only=False,robust=False,broad=False):
 scenario=json.loads((EXP/('robust_candidate.json' if robust else 'demo_candidate.json')).read_text());t0=scenario['T'];co=scenario['customer_id'];ids=set(scenario['services'])
 kind='benign' if control else 'rising';out=EXP/('robust_screen' if broad else ('robust_demo' if robust else 'demo'))/kind/arm;out.mkdir(parents=True,exist_ok=True);(out/'supervision').mkdir(exist_ok=True)
 lake=Lake();anchors0=lake.labels[lake.labels.timestamp_ms==t0].copy()
 if broad:ids=set(lake.routes(t0,set(lake.ids)).service_id)
 normal=pd.read_parquet(EXP/('robust_discovery' if robust else 'demo_discovery')/'normal_receipts.parquet')
 history=lake.telemetry[(lake.telemetry.timestamp_ms<t0)&~lake.telemetry.telemetry_id.isin(normal.telemetry_id)]
 history=pd.concat([history,normal],ignore_index=True)
 sim=copy.copy(lake);sim.telemetry=history.copy();sim.tables=dict(lake.tables)
 sim.tables['changes']=lake.tables['changes'][lake.tables['changes'].available_at_ms<=t0].copy()
 trainer=None
 if not forecast_only:
  from run_kumo import graph_from,predict,apply_cal,bundle_hash
  from kumo.engine import configure,Trainer
  configure(scratch_dir=str(out/'scratch'));trainer=Trainer.load(EXP/arm/'model',accelerator='mps')
 policy=None if forecast_only else json.loads((EXP/arm/'policy.json').read_text())
 mh=None if forecast_only else bundle_hash(EXP/arm/'model')
 guard=json.loads((EXP/'monitoring'/('robust_demo_policy.json' if robust else 'demo_policy.json')).read_text());forecast=None
 if robust:from robust_monitoring import statistics,score as robust_score
 if arm=='K_plus_chronos' or forecast_only:
  from forecast import Forecaster
  forecast=Forecaster('cuda' if forecast_only else 'cpu','float16',cache_only=not forecast_only)
 # Values remain below each signal's adaptive guard. A brief benign fluctuation
 # uses the same clients, topology and simulated change but returns to normal.
 zs=[0.,0.,.7,1.3,1.9,2.5,2.7,2.7,2.7,2.7,0.,0.,0.,0.,0.,0.]
 if control:zs=[0.,0.,.7,.3,0.,0.,0.,0.,0.,0.,0.,0.,0.,0.,0.,0.]
 trace=[];receipts=[]
 canonical_path=EXP/('robust_screen_receipts' if broad else ('robust_scenario_receipts' if robust else 'scenario_receipts'))/(kind+'.parquet')
 canonical=pd.read_parquet(canonical_path) if (forecast_only or arm!='K_base') and canonical_path.exists() else None
 template=sim.tables['changes'].sort_values('change_id').iloc[0].to_dict()
 for stage,z in enumerate(zs):
  decision=t0 if stage==0 else (t0+5*60_000 if stage==1 else t0+(stage-1)*H+5*60_000)
  anchors=anchors0.copy();anchors['timestamp_ms']=decision;anchors['horizon_end_ms']=decision+DAY
  anchors['row_id']=['SIM-'+x+'@'+str(decision) for x in anchors.company_id]
  anchors['target']=pd.NA;anchors['primary_incident_id']=pd.NA;anchors['phase']='controlled_demo'
  if stage==1 and not broad:
   change={**template,'change_id':'SIM-CHANGE-001','service_id':sorted(ids)[0],'announced_ms':t0,'planned_start_ms':t0+60_000,'executed_ms':t0+60_000,'available_at_ms':decision,'rollout_fraction':.25}
   sim.tables['changes']=pd.concat([sim.tables['changes'],pd.DataFrame([change])],ignore_index=True)
   dump(out/'change.json',change)
  if stage>=2:
   # Derive the generator's bounded inputs from prior available measurements;
   # these statistics are independent of labels and model scores.
   before,_=sim.project(anchors);services=before['services'].copy();services['service_id']=services.id.str.split('@').str[0]
   if robust:services=services.join(statistics(sim,decision,set(services.service_id)),on='service_id')
   rows=pd.DataFrame({'service_id':services.service_id,'timestamp_ms':t0+(stage-1)*H,'available_at_ms':decision})
   rows['telemetry_id']=['SIM-'+str(stage)+'-'+s for s in rows.service_id]
   for metric in METRICS:
    value=services[metric+('_robust_median' if robust else '_history_mean')].copy()
    if metric!='request_count':value=value+np.where(services.service_id.isin(ids),z,0)*services[metric+('_robust_scale' if robust else '_history_std')]
    if robust and metric!='request_count':
     ordinary=services[metric+'_history_mean']+np.where(services.service_id.isin(ids),z,0)*services[metric+'_history_std']
     value=np.minimum(value,ordinary)
    if metric=='error_rate':value=value.clip(0,1)
    elif metric in ['cpu_percent','memory_percent']:value=value.clip(0,100)
    else:value=value.clip(lower=0)
    rows[metric]=value.to_numpy()
   if canonical is not None:
    rows=canonical[canonical.telemetry_id.str.startswith('SIM-'+str(stage)+'-')].copy()
    assert len(rows)==len(services)
   sim.telemetry=pd.concat([sim.telemetry,rows],ignore_index=True);receipts.append(rows)
  started=time.monotonic();fc=None;meta={}
  if forecast:
   # Hourly context ends at the last completed hour. Receipts delivered at +5m
   # are available at the actual decision, so context_grid_origin is explicit.
   fc,path=forecast.origin(sim,decision,set(anchors.company_id),mode='controlled_replay')
   meta=json.loads((path/'manifest.json').read_text())
  frames,_=sim.project(anchors,forecasts=fc)
  if robust:monitor,service_rows=robust_score(frames,statistics(sim,decision,set(frames['services'].id.str.split('@').str[0])))
  else:monitor,service_rows=score_frames(frames)
  m=monitor[monitor.row_id==anchors[anchors.company_id==co].row_id.iloc[0]].iloc[0]
  if forecast_only:
   trace.append({'stage':stage,'T':decision,'cache_key':meta['cache_key'],'forecast_and_projection_seconds':time.monotonic()-started,'native_inference_seconds':meta['generation_seconds']});dump(out/'forecast_views.json',trace);continue
  write_frames(frames,out/'frames'/f'stage{stage}');anchors.to_parquet(out/f'stage{stage}_anchors.parquet',index=False)
  if robust:
   service_rows.to_parquet(out/f'stage{stage}_monitoring.parquet',index=False)
   monitor.to_parquet(out/f'stage{stage}_customer_monitoring.parquet',index=False)
  write_frames(frames,out/'active_source');graph=graph_from(out/'active_source',forecast is not None)
  import torch,random
  torch.manual_seed(20261204);np.random.seed(20261204);random.seed(20261204)
  pred=predict(trainer,graph,frames,anchors,out,f'stage{stage}');pred['score']=apply_cal(pred.score_raw,policy['calibration'])
  pred.to_parquet(out/f'stage{stage}_all_customers.parquet',index=False)
  target=pred[pred.company_id==co].iloc[0]
  entry={'stage':stage,'label':'Normal' if stage==0 else ('Change' if stage==1 else 'Telemetry '+str(stage-1)), 'T':decision,'customer_id':co,'z_injected':z,'score':float(target.score),'score_raw':float(target.score_raw),'threshold':policy['threshold'],'alert':bool(target.score>=policy['threshold']),'monitor_score':float(m.monitor_score),'monitor_threshold':guard['threshold_z'],'monitor_alert':bool(m.monitor_score>=guard['threshold_z']),'elapsed_seconds':time.monotonic()-started,'model_sha256':mh,'input_hash':fingerprint(frames),'forecast_cache_key':meta.get('cache_key'),'forecast_generated_at':meta.get('generated_at'),'forecast_original_seconds':meta.get('generation_seconds')}
  trace.append(entry);dump(out/'trace.json',trace);print(json.dumps(entry),flush=True)
  service_rows[service_rows.id.str.split('@').str[0].isin(ids)].to_parquet(out/f'stage{stage}_services.parquet',index=False)
  if stage==0:
   lake.routes(decision,{co}).to_parquet(out/'topology.parquet',index=False)
 if receipts:
  pd.concat(receipts).to_parquet(out/'generated_receipts.parquet',index=False)
  if arm=='K_base' and not forecast_only:
   canonical_path.parent.mkdir(exist_ok=True);pd.concat(receipts).to_parquet(canonical_path,index=False)
 if not forecast_only:
  checks={'weights_unchanged':bundle_hash(EXP/arm/'model')==mh,'monitor_quiet_all_steps':all(not r['monitor_alert'] for r in trace),'starts_below_model_threshold':not trace[0]['alert'],'has_crossing':any(r['alert'] for r in trace),'score_increases':max(r['score'] for r in trace)>trace[0]['score'],'source':'controlled synthetic stream, outcomes unused in generation'}
  if control:checks['benign_no_alert']=not any(r['alert'] for r in trace)
  dump(out/'checks.json',checks)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--arm',default='K_base');p.add_argument('--control',action='store_true');p.add_argument('--forecast-only',action='store_true');p.add_argument('--robust',action='store_true');p.add_argument('--broad',action='store_true');a=p.parse_args();run(a.arm,a.control,a.forecast_only,a.robust,a.broad)
