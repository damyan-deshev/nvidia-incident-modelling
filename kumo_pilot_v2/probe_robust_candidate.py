"""Fast same-clock change probe before the complete isolated replay."""
import json,random
import numpy as np,pandas as pd,torch
from data import EXP,H,Lake,write_frames
from run_kumo import graph_from,predict,apply_cal
from kumo.engine import Trainer,configure

def probe(lake,trainer,co,stage,out):
 root=EXP/'robust_screen/rising/K_base';frames={p.stem:pd.read_parquet(p) for p in (root/'frames'/f'stage{stage}').glob('*.parquet')};anchors=pd.read_parquet(root/f'stage{stage}_anchors.parquet');t=int(anchors.timestamp_ms.iloc[0]);t0=json.loads((EXP/'robust_candidate.json').read_text())['T'];sid=sorted(lake.routes(t0,{co}).service_id.unique())[0]
 template=lake.tables['changes'][lake.tables['changes'].available_at_ms<=t0].sort_values('change_id').iloc[0]
 change={'id':'SIM-CHANGE-001:executed@'+str(t),'service_key':sid+'@'+str(t),'kind':'executed','age_hours':(t-t0-60000)/H,'change_type':template.change_type,'risk_class':template.risk_class,'rollout_fraction':.25}
 frames['changes']=pd.concat([frames['changes'],pd.DataFrame([change])],ignore_index=True).sort_values('id').reset_index(drop=True)
 write_frames(frames,out/'active_source');graph=graph_from(out/'active_source');torch.manual_seed(20261204);np.random.seed(20261204);random.seed(20261204)
 d=predict(trainer,graph,frames,anchors,out,co+'_'+str(stage));c=json.loads((EXP/'K_base/policy.json').read_text())['calibration'];return float(apply_cal(d.loc[d.company_id==co,'score_raw'],c)[0])
if __name__=='__main__':
 out=EXP/'robust_probe';out.mkdir(exist_ok=True);(out/'supervision').mkdir(exist_ok=True);configure(scratch_dir=str(out/'scratch'));trainer=Trainer.load(EXP/'K_base/model',accelerator='mps');lake=Lake();print(probe(lake,trainer,'CO-016295',5,out),flush=True)
