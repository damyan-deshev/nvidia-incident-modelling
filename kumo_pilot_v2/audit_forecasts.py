"""Verify native forecast cache content, cutoffs, coverage and quantile ordering."""
import json,hashlib
from datetime import datetime
import numpy as np,pandas as pd
from data import EXP,dump

def main():
 observations=pd.read_parquet(EXP/'chronos/observations.parquet');keys=set(observations.cache_key)
 checks={'backtest_has_77_origins':observations.origin_ms.nunique()==77};metrics={'cache_entries':0,'service_origins':0,'input_cells':0,'missing_input_cells':0,'forecast_cells':0,'quantile_pairs':0,'quantile_crossings':0};failures=[]
 for folder in sorted((EXP/'chronos/cache').iterdir()):
  if not (folder/'manifest.json').exists():continue
  meta=json.loads((folder/'manifest.json').read_text());ctx=np.load(folder/'inputs.npz')['context'];receipts=pd.read_parquet(folder/'source_receipts.parquet');fc=np.load(folder/'forecasts.npz')
  if hashlib.sha256(ctx.tobytes()).hexdigest()!=meta['context_sha256']:failures.append(folder.name+':input_hash')
  if not ((receipts.timestamp_ms<=meta['origin_ms'])&(receipts.available_at_ms<=meta['origin_ms'])).all():failures.append(folder.name+':availability')
  if meta['input_max_available_at_ms']>meta['input_cutoff_ms']:failures.append(folder.name+':cutoff')
  if datetime.fromisoformat(meta['generated_at']).timestamp()*1000<=meta['origin_ms']:failures.append(folder.name+':generated_at')
  n=len(meta['services']);metrics['cache_entries']+=1;metrics['service_origins']+=n;metrics['input_cells']+=ctx.size;metrics['missing_input_cells']+=int(np.isnan(ctx).sum())
  for name in ['steps','max','sum']:
   x=fc[name]
   if x.shape!=(n,5,24 if name=='steps' else 1,3) or not np.isfinite(x).all():failures.append(folder.name+':'+name)
   dif=np.diff(x,axis=-1);metrics['forecast_cells']+=x.size;metrics['quantile_pairs']+=dif.size;metrics['quantile_crossings']+=int((dif<0).sum())
  keys.discard(folder.name)
 checks.update(all_referenced_cache_entries_present=not keys,content_and_temporal_checks=not failures,all_augmented_features_finite=bool(np.isfinite(observations.filter(regex='^fc_').to_numpy()).all()))
 metrics['input_missing_fraction']=metrics['missing_input_cells']/metrics['input_cells'];metrics['quantile_crossing_fraction']=metrics['quantile_crossings']/metrics['quantile_pairs']
 result={'passed':all(checks.values()),'checks':checks,'metrics':metrics,'failures':failures};dump(EXP/'forecast_acceptance.json',result);print(json.dumps(result,indent=2));assert result['passed']
if __name__=='__main__':main()
