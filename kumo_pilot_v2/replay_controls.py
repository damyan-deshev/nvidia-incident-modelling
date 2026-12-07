"""Frozen-model replay counterfactuals at one identical decision clock."""
import json,random
import numpy as np,pandas as pd,torch
from data import EXP,dump,write_frames,fingerprint
from run_kumo import graph_from,predict,apply_cal,bundle_hash
from kumo.engine import Trainer,configure

def main():
 results=[];co=json.loads((EXP/'robust_candidate.json').read_text())['customer_id'];cross_stage=next(x['stage'] for x in json.loads((EXP/'robust_demo/rising/K_base/trace.json').read_text()) if x['alert'])
 for arm in ['K_base','K_plus_chronos']:
  policy=json.loads((EXP/arm/'policy.json').read_text());mh=bundle_hash(EXP/arm/'model')
  out=EXP/'controls'/arm;out.mkdir(parents=True,exist_ok=True);(out/'supervision').mkdir(exist_ok=True)
  configure(scratch_dir=str(out/'scratch'));trainer=Trainer.load(EXP/arm/'model',accelerator='mps')
  for name,kind,remove in [('rising','rising',False),('rising_repeat','rising',False),('benign','benign',False),('rising_without_change','rising',True)]:
   source=EXP/'robust_demo'/kind/arm;stage=cross_stage
   frames={p.stem:pd.read_parquet(p) for p in (source/'frames'/f'stage{stage}').glob('*.parquet')}
   if remove:frames['changes']=frames['changes'][~frames['changes'].id.str.startswith('SIM-CHANGE-001:')].reset_index(drop=True)
   anchors=pd.read_parquet(source/f'stage{stage}_anchors.parquet');write_frames(frames,out/'active_source');graph=graph_from(out/'active_source',arm=='K_plus_chronos')
   torch.manual_seed(20261204);np.random.seed(20261204);random.seed(20261204)
   pred=predict(trainer,graph,frames,anchors,out,name);raw=float(pred.loc[pred.company_id==co,'score_raw'].iloc[0]);score=float(apply_cal([raw],policy['calibration'])[0])
   results.append({'arm':arm,'condition':name,'decision_ms':int(anchors.timestamp_ms.iloc[0]),'score':score,'threshold':policy['threshold'],'alert':score>=policy['threshold'],'input_hash':fingerprint(frames),'model_sha256':mh})
  assert bundle_hash(EXP/arm/'model')==mh
 checks={}
 for arm in ['K_base','K_plus_chronos']:
  d={x['condition']:x for x in results if x['arm']==arm}
  checks[arm+'_repeatability_within_1e_7']=abs(d['rising']['score']-d['rising_repeat']['score'])<1e-7
  checks[arm+'_same_decision_clock']=len({x['decision_ms'] for x in d.values()})==1
  reference=json.loads((EXP/'robust_demo/rising'/arm/'trace.json').read_text())[cross_stage]['score']
  checks[arm+'_saved_live_agreement']=abs(reference-d['rising']['score'])<1e-7
 dump(EXP/'replay_controls.json',{'passed':all(checks.values()),'checks':checks,'scores':results});assert all(checks.values())
if __name__=='__main__':main()
