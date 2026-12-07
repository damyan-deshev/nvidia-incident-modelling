"""One actual model inference for the interactive demo's selected receipt view."""
import argparse,json,time,random
PROCESS_STARTED=time.monotonic()
from datetime import datetime,timezone
import pandas as pd,numpy as np,torch
from data import EXP,dump,fingerprint
from run_kumo import graph_from,predict,apply_cal,bundle_hash
from robust_monitoring import score as robust_score
from kumo.engine import configure,Trainer
p=argparse.ArgumentParser();p.add_argument('--arm',choices=['K_base','K_plus_chronos'],required=True);p.add_argument('--kind',choices=['rising','benign'],required=True);p.add_argument('--stage',type=int,required=True);a=p.parse_args();assert 0<=a.stage<16
root=EXP/'robust_demo'/a.kind/a.arm;source=root/'frames'/f'stage{a.stage}'
frames={f.stem:pd.read_parquet(f) for f in source.glob('*.parquet')};assert frames
anchors=pd.read_parquet(root/f'stage{a.stage}_anchors.parquet');case=json.loads((EXP/'robust_candidate.json').read_text())
out=EXP/'live';out.mkdir(exist_ok=True);(out/'supervision').mkdir(exist_ok=True)
configure(scratch_dir=str(out/'scratch'));started=time.monotonic();trainer=Trainer.load(EXP/a.arm/'model',accelerator='mps')
policy=json.loads((EXP/a.arm/'policy.json').read_text());mh=bundle_hash(EXP/a.arm/'model')
torch.manual_seed(20261204);np.random.seed(20261204);random.seed(20261204)
# The connector's directory must be predict()'s active_source directory.
from data import write_frames
write_frames(frames,out/'active_source');graph=graph_from(out/'active_source',a.arm=='K_plus_chronos')
pred=predict(trainer,graph,frames,anchors,out,'current');row=pred[pred.company_id==case['customer_id']].iloc[0]
score=float(apply_cal([row.score_raw],policy['calibration'])[0]);stats=pd.read_parquet(root/f'stage{a.stage}_monitoring.parquet').set_index('service_id');stats=stats[[c for c in stats if c.endswith('_robust_median') or c.endswith('_robust_scale')]];monitor,_=robust_score(frames,stats);m=float(monitor[monitor.row_id==row.row_id].monitor_score.iloc[0]);guard=json.loads((EXP/'monitoring/robust_demo_policy.json').read_text())
result={'arm':a.arm,'kind':a.kind,'stage':a.stage,'T':int(row.timestamp_ms),'score':score,'threshold':policy['threshold'],'alert':score>=policy['threshold'],'monitor_score':m,'monitor_threshold':guard['threshold_z'],'monitor_alert':m>=guard['threshold_z'],'seconds':time.monotonic()-started,'model_sha256':mh,'input_hash':fingerprint(frames),'actual_inference':True}
assert bundle_hash(EXP/a.arm/'model')==mh
result['generated_at']=datetime.now(timezone.utc).isoformat()
result['customer_id']=case['customer_id']
result['total_process_seconds']=time.monotonic()-PROCESS_STARTED
with (out/'history.jsonl').open('a') as f:f.write(json.dumps(result)+'\n')
dump(out/'result.json',result);print(json.dumps(result),flush=True)
