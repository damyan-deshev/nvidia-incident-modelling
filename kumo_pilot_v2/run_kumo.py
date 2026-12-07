"""Train/evaluate genuine Kumo relational models with disjoint temporal inputs."""
import argparse, json, shutil, time, hashlib, os
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from sklearn.metrics import average_precision_score, roc_auc_score, brier_score_loss, log_loss
from sklearn.linear_model import LogisticRegression
from data import EXP, CONFIG, DAY, H, Lake, dump, sha, fingerprint, write_frames
from kumo.engine import FileConnector, Table, Graph, PredictiveQuery, TrainingTable, Trainer, PredictionTable, configure
from kumoapi.graph import Edge
from kumoapi.model_plan import RunMode,GNNModelPlan,LRSchedulerConfig
from kumoapi.train import TrainingTableSpec
QUERY='PREDICT customers.target FOR EACH customers.id'
def load_forecasts(required_origins):
 required=set(map(int,required_origins))
 while True:
  try:
   fc=pd.read_parquet(EXP/'chronos/observations.parquet')
   if required.issubset(set(fc.origin_ms)):return fc
  except (FileNotFoundError,OSError):pass
  print('Waiting for complete forecast origins for the next partition',flush=True)
  time.sleep(15)
EDGES=[('routes','customer_id','customers'),('routes','application_id','applications'),('routes','service_key','services'),('routes','infra_id','infrastructure'),('metrics','service_key','services'),('changes','service_key','services')]

def graph_from(path,augmented=False):
 c=FileConnector(root_dir=str(path))
 names=['customers','routes','applications','services','infrastructure','metrics','changes']+(['forecasts'] if augmented else [])
 tables={n:Table.from_source_table(c[n+'.parquet'],primary_key='id') for n in names}
 return Graph(tables=tables,edges=[Edge(*e) for e in EDGES+([('forecasts','service_key','services')] if augmented else [])])
def bundle_hash(bundle):
 return sha(''.join(str(p.relative_to(bundle))+hashlib.file_digest(p.open('rb'),'sha256').hexdigest() for p in sorted(bundle.rglob('*')) if p.is_file()))
def snapshot_frames(graph,frames,path):
 write_frames(frames,path)
 return graph.snapshot(timestamp_precision='milliseconds')
def predict(trainer,graph,frames,anchors,run,name):
 snapshot=snapshot_frames(graph,frames,run/'active_source')
 pop=anchors[['row_id']].rename(columns={'row_id':'ENTITY1'})
 pop.to_parquet(run/'supervision/population.parquet',index=False)
 q=PredictiveQuery(graph,QUERY)
 table=PredictionTable.from_source_table(FileConnector(root_dir=str(run/'supervision'))['population.parquet'],pq=q,snapshot=snapshot)
 start=time.monotonic()
 scores=trainer.predict(table,snapshot=snapshot,binary_classification_threshold=0.5).frame
 assert scores.ENTITY.is_unique and set(scores.ENTITY)==set(anchors.row_id)
 scores=scores.rename(columns={'ENTITY':'row_id','True_PROB':'score_raw'})
 result=anchors.merge(scores[['row_id','score_raw']],on='row_id',validate='one_to_one')
 assert result.score_raw.between(0,1).all()
 result.to_parquet(run/(name+'_predictions.parquet'),index=False)
 dump(run/(name+'_inference.json'),{'seconds':time.monotonic()-start,'snapshot_id':snapshot.id,'input_hash':fingerprint(frames),'rows':len(result)})
 return result

def calibrate(df):
 x=np.log(np.clip(df.score_raw.to_numpy(),1e-7,1-1e-7)/(1-np.clip(df.score_raw.to_numpy(),1e-7,1-1e-7)))[:,None]
 if df.target.nunique()<2 or np.std(x)<1e-8:return {'slope':1.,'intercept':0.,'method':'identity'}
 model=LogisticRegression(C=1e6,max_iter=1000).fit(x,df.target)
 slope=float(model.coef_[0,0]);intercept=float(model.intercept_[0])
 return {'slope':slope,'intercept':intercept,'method':'validation_logit'} if slope>0 else {'slope':1.,'intercept':0.,'method':'identity_nonpositive_slope'}
def apply_cal(s,c):
 p=np.clip(np.asarray(s),1e-7,1-1e-7)
 z=c['slope']*np.log(p/(1-p))+c['intercept']
 return 1/(1+np.exp(-np.clip(z,-700,700)))
def metrics(df,impacts,threshold):
 y=df.target.to_numpy(bool);p=df.score.to_numpy(float);a=p>=threshold
 result={'rows':len(df),'positives':int(y.sum()),'prevalence':float(y.mean()),'average_precision':float(average_precision_score(y,p)) if y.any() else None,'roc_auc':float(roc_auc_score(y,p)) if len(np.unique(y))==2 else None,'brier':float(brier_score_loss(y,p)),'log_loss':float(log_loss(y,p,labels=[False,True])),'alerts':int(a.sum()),'true_alerts':int((a&y).sum()),'false_alerts':int((a&~y).sum()),'alert_rate':float(a.mean()),'precision':float((a&y).sum()/a.sum()) if a.any() else None,'recall':float((a&y).sum()/y.sum()) if y.any() else None}
 chosen=[]
 for _,g in df.groupby('timestamp_ms'):
  g=g.assign(tie=g.row_id.map(sha)).sort_values(['score','tie'],ascending=[False,True]);chosen.extend(g.head(int(np.ceil(len(g)*.01))).row_id)
 top=df.row_id.isin(chosen).to_numpy();result['daily_top_1pct']={'alerts':int(top.sum()),'precision':float(y[top].mean()),'recall':float(y[top].sum()/y.sum()) if y.any() else None}
 linked=df[['row_id','company_id','timestamp_ms','horizon_end_ms']].merge(impacts[['company_id','incident_id','onset_ms']],on='company_id')
 linked=linked[(linked.onset_ms>linked.timestamp_ms)&(linked.onset_ms<=linked.horizon_end_ms)]
 all_f=set(linked.incident_id);alert_ids=set(df.loc[a,'row_id']);hits=linked[linked.row_id.isin(alert_ids)]
 lead=hits.assign(lead_hours=(hits.onset_ms-hits.timestamp_ms)/H).groupby('incident_id').lead_hours.max()
 result['family']={'count':len(all_f),'alerted':hits.incident_id.nunique(),'recall':hits.incident_id.nunique()/len(all_f) if all_f else None,'median_best_daily_lead_hours':float(lead.median()) if len(lead) else None,'daily_budget_recall':linked[linked.row_id.isin(chosen)].incident_id.nunique()/len(all_f) if all_f else None}
 bins=[]
 for _,g in df.groupby(pd.cut(df.score,bins=[0,.005,.01,.02,.05,.1,.25,.5,1.],include_lowest=True),observed=True):bins.append({'n':len(g),'mean_score':float(g.score.mean()),'observed':float(g.target.mean())})
 result['calibration_bins']=bins
 return result

def install_sampling_audit(run):
 from kumo_core.diskgraph.lightning_data import DiskgraphLightningDataModule
 original=DiskgraphLightningDataModule.transfer_batch_to_device
 counts=[]
 def observed(self,batch,device,dataloader_idx):
  if len(counts)<12 and hasattr(batch,'node_types'):
   entry={'nodes':{n:int(batch[n].num_nodes or 0) for n in batch.node_types},'edges':{'|'.join(e):int(batch[e].edge_index.shape[1]) for e in batch.edge_types}}
   counts.append(entry);dump(run/'native_sample_audit.json',counts)
  return original(self,batch,device,dataloader_idx)
 DiskgraphLightningDataModule.transfer_batch_to_device=observed

def run(arm,accelerator,seed=None):
 if seed is not None: CONFIG['seeds']=[seed]
 canonical_arm=arm
 if seed is not None: arm=arm+'_seed'+str(seed)
 run=EXP/arm;run.mkdir(exist_ok=True);(run/'supervision').mkdir(exist_ok=True)
 configure(scratch_dir=str(run/'scratch'))
 torch.set_num_threads(6)
 install_sampling_audit(run)
 lake=Lake();fc=load_forecasts(lake.labels.loc[lake.labels.phase=='train','timestamp_ms'].unique()) if canonical_arm=='K_plus_chronos' else None
 train=lake.labels[lake.labels.phase=='train'].copy()
 f,a=lake.project(train,forecasts=fc);write_frames(f,run/'active_source')
 graph=graph_from(run/'active_source',fc is not None);graph.validate()
 q=PredictiveQuery(graph,QUERY);q.validate();assert q._parsed.query.get_exclude_cols_dict()['customers']==['target']
 snapshot=graph.snapshot(timestamp_precision='milliseconds')
 # Inner checkpoint holdout is part of the outer training period. External
 # validation/test inputs never enter fitted graph statistics or model selection.
 tt=train[['row_id','target']].rename(columns={'row_id':'ENTITY1','target':'TARGET1'})
 tt['SPLIT']=np.where(train.timestamp_ms==train.timestamp_ms.max(),2,np.where(train.timestamp_ms>train.timestamp_ms.max()-7*DAY,1,0)).astype('int64')
 tt.to_parquet(run/'supervision/training.parquet',index=False)
 spec=TrainingTableSpec(split_col='SPLIT')
 table=TrainingTable.from_source_table(FileConnector(root_dir=str(run/'supervision'))['training.parquet'],spec,pq=q,snapshot=snapshot)
 plan=q.suggest_model_plan(snapshot,run_mode=RunMode.FAST,train_table_spec=spec)
 plan.training_job.num_experiments=1;plan.training_job.manual_seed=CONFIG['seeds'][0]
 plan.training_job.refit_trainval=False;plan.training_job.refit_full=False
 plan.training_job.pruning=None;plan.training_job.disable_explain=True;plan.training_job.disable_compilation=True
 plan.training_job.metrics=['auroc','ap'];plan.training_job.tune_metric='loss'
 plan.optimization.lr_scheduler=[LRSchedulerConfig(name='constant_with_warmup',interval='step',kwargs={'warmup_ratio_or_steps':0.1})]
 plan.optimization.base_lr=[CONFIG['learning_rate']];plan.optimization.weight_decay=[CONFIG['weight_decay']]
 plan.model_architecture.num_pre_message_passing_layers=[1];plan.model_architecture.num_post_message_passing_layers=[2];plan.model_architecture.activation=['relu']
 plan.optimization.max_epochs=CONFIG['epochs'];plan.optimization.min_steps_per_epoch=1
 plan.optimization.max_steps_per_epoch=int(np.ceil((tt.SPLIT==0).sum()/CONFIG['batch_size']));plan.optimization.batch_size=[CONFIG['batch_size']]
 plan.neighbor_sampling.num_neighbors=[CONFIG['neighbor_sampling']]
 plan.model_architecture.model=[GNNModelPlan(channels=[CONFIG['channels']],aggregation=[['sum','mean','max']],dropout=[0.0])]
 dump(run/'plan.json',plan.as_json());dump(run/'training_input.json',{'hash':fingerprint(f),'common_input_hash':fingerprint({n:d for n,d in f.items() if n!='forecasts'}),'tables':{n:len(d) for n,d in f.items()},'snapshot_id':snapshot.id,'audit':a,'internal_split':tt.groupby('SPLIT').TARGET1.agg(['count','sum']).to_dict()})
 if not (run/'model').exists():
  st=time.monotonic();trainer=Trainer(plan,accelerator=accelerator);result=trainer.fit(table,snapshot=snapshot)
  shutil.copytree(result.bundle_dir,run/'model')
  dump(run/'fit.json',{'seconds':time.monotonic()-st,'metrics':{k:float(v) if np.isfinite(v) else None for k,v in result.metrics.items()},'original_bundle':str(result.bundle_dir),'accelerator':accelerator,'engine':'1.1.0'})
 trainer=Trainer.load(run/'model',accelerator=accelerator)
 model_hash=bundle_hash(run/'model')
 predictions={}
 for phase in ['validation','test']:
  anchors=lake.labels[lake.labels.phase==phase]
  if fc is not None:fc=load_forecasts(anchors.timestamp_ms.unique())
  frames,_=lake.project(anchors,forecasts=fc)
  predictions[phase]=predict(trainer,graph,frames,anchors,run,phase)
 cal=calibrate(predictions['validation'])
 for d in predictions.values():d['score']=apply_cal(d.score_raw,cal)
 threshold=float(np.quantile(predictions['validation'].score,.99,method='higher'))
 policy={'calibration':cal,'threshold':threshold,'comparison':'>=','selected_on':'mature external validation','model_sha256':model_hash}
 dump(run/'policy.json',policy)
 report={phase:metrics(d,lake.impacts,threshold) for phase,d in predictions.items()}
 report['test_family_separated']=metrics(predictions['test'][predictions['test'].family_separated],lake.impacts,threshold)
 for phase,d in predictions.items():d.to_parquet(run/(phase+'_predictions.parquet'),index=False)
 assert bundle_hash(run/'model')==model_hash
 dump(run/'evaluation.json',report);print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--arm',default='K_base',choices=['K_base','K_plus_chronos']);p.add_argument('--accelerator',default='mps');p.add_argument('--seed',type=int);a=p.parse_args();run(a.arm,a.accelerator,a.seed)
