"""Independent temporal, labels, graph and train-statistics acceptance checks."""
import json,argparse
from pathlib import Path
import pandas as pd
import numpy as np
import duckdb
from data import Lake, EXP, DATA, START, DAY,H,CONFIG,active,fingerprint,dump

def main(arm="K_base"):
 l=Lake();a=l.labels;tests={}
 with duckdb.connect() as c:
  c.register('anchors',a);c.register('impacts',l.impacts)
  derived=c.execute('SELECT a.row_id, count(i.impact_id)>0 AS recomputed FROM anchors a LEFT JOIN impacts i ON a.company_id=i.company_id AND i.onset_ms>a.timestamp_ms AND i.onset_ms<=a.horizon_end_ms GROUP BY a.row_id').df()
  j=a.merge(derived,on='row_id');tests['all_labels_independently_recomputed']=bool((j.target==j.recomputed).all())
  links=c.execute('SELECT DISTINCT a.phase,i.incident_id FROM anchors a JOIN impacts i ON a.company_id=i.company_id AND i.onset_ms>a.timestamp_ms AND i.onset_ms<=a.horizon_end_ms').df()
  fs={p:set(g.incident_id) for p,g in links.groupby('phase')}
  tests['incident_families_disjoint']=all(not(fs[x]&fs[y]) for x,y in [('train','validation'),('train','test'),('validation','test')])
 tests['maturity_train']=bool((a.loc[a.phase=='train','horizon_end_ms']+72*H<=START+54*DAY).all())
 tests['maturity_validation']=bool((a.loc[a.phase=='validation','horizon_end_ms']+72*H<=START+72*DAY).all())
 tests['test_all_calendar']=len(a[a.phase=='test'])==CONFIG['cohort_n']*18
 tests['ongoing_not_oracle_filtered']=int(a.ongoing_impact.sum())>0
 ca=l.tables['customer_app_history'];old=active(ca,1789162181802);new=active(ca,1789162181803)
 tests['delayed_mapping_before']=set(old[old.mapping_id.isin(['CA-000000117','CA-000000118'])].app_id)=={'APP-00536'}
 tests['delayed_mapping_after']=set(new[new.mapping_id.isin(['CA-000000117','CA-000000118'])].app_id)=={'APP-01682'}
 # Future relationship revision is not allowed to revise an earlier view.
 t=int(a.timestamp_ms.min());base=l.routes(t,set(l.ids));extra=ca.iloc[[0]].copy();extra['company_id']=l.ids[0];extra['mapping_id']='DEMO-FUTURE';extra['available_at_ms']=t+1;extra['valid_from_ms']=t-H
 l.tables['customer_app_history']=pd.concat([ca,extra],ignore_index=True)
 tests['future_mapping_invariant']=base.equals(l.routes(t,set(l.ids)));l.tables['customer_app_history']=ca
 # Native engine uses three message-passing layers and reaches source records.
 config=json.loads((EXP/arm/'model/model/config.json').read_text());audit=json.loads((EXP/arm/'native_sample_audit.json').read_text())
 tests['three_message_passing_layers']=config['model']['num_mp_layers']==3
 tests['native_samples_reach_all_seven_tables']=all(all(b['nodes'].get(n,0)>0 for n in ['customers','routes','services','applications','infrastructure','changes','metrics']) for b in audit)
 train_counts=json.loads((EXP/arm/'training_input.json').read_text())['tables']
 enc=json.loads((EXP/arm/'model/model/encoders.json').read_text())['encoders']
 counts={table:sorted(set(int(v['_stats']['COUNT']) for v in columns.values() if 'COUNT' in v.get('_stats',{}))) for table,columns in enc.items()}
 tests['stored_encoders_only_training_rows']=all(not v or v==[train_counts[k]] for k,v in counts.items())
 tests['target_excluded']=config['encoder']['exclude_cols_dict']['customers']==['target']
 tests['no_future_statistics_rows']=train_counts['customers']==len(a[a.phase=='train']) and set(a[a.phase=='train'].row_id).isdisjoint(a[a.phase!='train'].row_id)
 source=pd.read_parquet(EXP/arm/'active_source/metrics.parquet')
 tests['missing_values_preserved']=bool(source.isna().any().any())
 if arm.startswith('K_plus_chronos'):
  tests['native_samples_reach_forecasts']=all(b['nodes'].get('forecasts',0)>0 for b in audit)
  fc=pd.read_parquet(EXP/'chronos/observations.parquet');aa=a[a.timestamp_ms==t]
  original,_=l.project(aa,forecasts=fc)
  future=fc[fc.origin_ms==t].copy();future['origin_ms']=t+1
  expanded,_=l.project(aa,forecasts=pd.concat([fc,future],ignore_index=True))
  tests['future_forecast_origins_invariant']=fingerprint(original)==fingerprint(expanded)
 report={'checks':tests,'passed':all(tests.values()),'family_counts':{k:len(v) for k,v in fs.items()},'training_encoder_counts':counts,'ongoing_anchors_retained':int(a.ongoing_impact.sum()),'model_graph_layers':3}
 dump(EXP/arm/'acceptance.json',report)
 if arm=='K_base':dump(EXP/'acceptance.json',report)
 print(json.dumps(report,indent=2))
 if not report['passed']:raise AssertionError(report)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--arm',default='K_base');main(p.parse_args().arm)
