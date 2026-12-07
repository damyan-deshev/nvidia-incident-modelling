"""Frozen-weight fixed-clock receipt replay with recorded invariance checks."""
import argparse,json,time
from pathlib import Path
import pandas as pd
import numpy as np
from data import Lake, EXP, H, DAY, sha, dump, fingerprint
from run_kumo import graph_from,predict,apply_cal,bundle_hash,install_sampling_audit
from kumo.engine import configure,Trainer
from receipts import ReceiptStore

def make_case(lake):
 path=EXP/'replay_case.json'
 if path.exists():return json.loads(path.read_text())
 candidates=[]
 ch=lake.tables['changes']
 for t,anchors in lake.labels[lake.labels.phase=='test'].groupby('timestamp_ms'):
  t=int(t);r=lake.routes(t,set(anchors.company_id))
  c=ch[(ch.executed_ms>t-6*H)&(ch.available_at_ms<=t)&ch.service_id.isin(r.service_id)]
  for row in c.itertuples():
   m=lake.telemetry[(lake.telemetry.service_id==row.service_id)&(lake.telemetry.timestamp_ms>row.executed_ms)&(lake.telemetry.timestamp_ms<=t)&(lake.telemetry.available_at_ms<=t)].sort_values('available_at_ms')
   if len(m)<2:continue
   customer=sorted(r[r.service_id==row.service_id].company_id.unique(),key=sha)[0]
   candidates.append((sha(row.change_id+customer),t,customer,row.change_id,m.tail(2).telemetry_id.tolist()))
 assert candidates
 _,t,co,cid,mids=min(candidates)
 recs=[{'kind':'change','record':ch[ch.change_id==cid].iloc[0].to_dict()}]+[{'kind':'telemetry','record':lake.telemetry[lake.telemetry.telemetry_id==mid].iloc[0].to_dict()} for mid in mids]
 case={'selection':'minimum SHA256(change_id + customer_id), public receipts only','customer_id':co,'T':t,'horizon_end_ms':t+DAY,'mode':'fixed_T_receipt_release','withheld':[cid,*mids],'receipts':recs}
 dump(path,case);return json.loads(path.read_text())

def run(arm,accelerator):
 lake=Lake();case=make_case(lake);root=EXP/arm;out=root/'replay';out.mkdir(exist_ok=True)
 (out/'supervision').mkdir(exist_ok=True);configure(scratch_dir=str(out/'scratch'));install_sampling_audit(out)
 anchors=lake.labels[lake.labels.timestamp_ms==case['T']]
 target=anchors[anchors.company_id==case['customer_id']]
 policy=json.loads((root/'policy.json').read_text());mh=bundle_hash(root/'model');trainer=Trainer.load(root/'model',accelerator=accelerator)
 withheld=list(case['withheld']);extra_m=None;extra_c=None
 seen=ReceiptStore();trace=[];graph=None;chronos=None;forecast_meta={}
 if arm=='K_plus_chronos':
  from forecast import Forecaster
  settings=json.loads((EXP/'chronos/settings.json').read_text())
  chronos=Forecaster('cpu',settings['dtype'])
 def build():
  nonlocal forecast_meta
  fc=None;forecast_seconds=0.
  if chronos:
   started=time.monotonic();fc,cache_path=chronos.origin(lake,case['T'],set(anchors.company_id),withheld=withheld,extra_metrics=extra_m,mode='replay');forecast_seconds=time.monotonic()-started
   forecast_meta=json.loads((cache_path/'manifest.json').read_text())
  frames,_=lake.project(anchors,withheld=withheld,extra_metrics=extra_m,extra_changes=extra_c,forecasts=fc)
  return frames,forecast_seconds
 def score(stage):
  nonlocal graph
  start=time.monotonic();frames,forecast_seconds=build()
  from data import write_frames
  write_frames(frames,out/'active_source')
  if graph is None:graph=graph_from(out/'active_source',chronos is not None)
  result=predict(trainer,graph,frames,target,out,stage)
  raw=float(result.score_raw.iloc[0]);cal=float(apply_cal([raw],policy['calibration'])[0]);alert=cal>=policy['threshold']
  entry={'stage':stage,'customer_id':case['customer_id'],'T':case['T'],'horizon_end_ms':case['horizon_end_ms'],'mode':case['mode'],'withheld':list(withheld),'received':list(seen.records),'model_sha256':mh,'input_hash':fingerprint(frames),'score_raw':raw,'score':cal,'threshold':policy['threshold'],'alert':alert,'new_alert':alert and (not trace or not trace[-1]['alert']),'forecast_seconds':forecast_seconds,'forecast_cache_key':forecast_meta.get('cache_key'),'forecast_generated_at':forecast_meta.get('generated_at'),'forecast_original_compute_seconds':forecast_meta.get('generation_seconds'),'elapsed_seconds':time.monotonic()-start}
  trace.append(entry);dump(out/'trace.json',trace);print(json.dumps(entry),flush=True)
  return frames
 frames=score('initial')
 for i,receipt in enumerate(case['receipts']):
  rec=receipt['record'];key=rec.get('change_id',rec.get('telemetry_id'));assert seen.accept(receipt)=='accepted';withheld.remove(key)
  frames=score('change' if i==0 else f'telemetry_{i}')
 tests={}
 # Duplicates are identified by source identity/content; conflicting copies
 # cannot silently replace an already observed version.
 rec=case['receipts'][-1]['record'];key=rec['telemetry_id'];before_seen=dict(seen.records)
 tests['duplicate_idempotent']=seen.accept(case['receipts'][-1])=='duplicate' and seen.records==before_seen
 conflict=dict(rec);conflict['cpu_percent']=float(rec['cpu_percent'])+1
 try:
  seen.accept({'kind':'telemetry','record':conflict})
  tests['conflicting_receipt_rejected']=False
 except ValueError:
  tests['conflicting_receipt_rejected']=seen.records==before_seen
 final_hash=fingerprint(frames)
 relevant=set(lake.routes(case['T'],set(anchors.company_id)).service_id)
 unrelated=lake.tables['services'][~lake.tables['services'].service_id.isin(relevant)].service_id.iloc[0]
 extra_m=pd.DataFrame([{**rec,'telemetry_id':'DEMO-UNRELATED','service_id':unrelated}])
 # For both models source filtering removes unrelated rows before forecasting.
 control,_=build();tests['unrelated_input_unchanged']=fingerprint(control)==final_hash
 extra_m=pd.DataFrame([{**rec,'telemetry_id':'DEMO-FUTURE-AVAILABILITY','available_at_ms':case['T']+1}])
 control,_=build();tests['future_availability_input_unchanged']=fingerprint(control)==final_hash
 extra_m=pd.DataFrame([{**rec,'telemetry_id':'DEMO-FUTURE-EVENT','available_at_ms':case['T'],'timestamp_ms':case['T']+H}])
 control,_=build();tests['future_event_input_unchanged']=fingerprint(control)==final_hash
 tests['weights_unchanged']=bundle_hash(root/'model')==mh
 tests['all_receipts_released']=not withheld
 tests['all_controls_passed']=all(tests.values());dump(out/'checks.json',tests)
 if not tests['all_controls_passed']:raise AssertionError(tests)
 # Sensitivity is measured from the real model and receives no causal label.
 dump(out/'summary.json',{'case':case,'scores':[{'stage':x['stage'],'score':x['score'],'alert':x['alert']} for x in trace],'change_delta':trace[1]['score']-trace[0]['score'],'telemetry_delta':trace[-1]['score']-trace[1]['score'],'checks':tests})
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--arm',default='K_base');p.add_argument('--accelerator',default='mps');a=p.parse_args();run(a.arm,a.accelerator)
