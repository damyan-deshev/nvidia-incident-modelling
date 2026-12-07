"""Preserve measured Strix replay execution costs when its queue completes."""
import json,subprocess,time
import numpy as np
from data import EXP,dump
SSH=['ssh','-i','/Users/damyandeshev/.ssh/ariadne_192_168_1_117_ed25519','-o','BatchMode=yes','deshev@192.168.1.117']
REMOTE='/home/deshev/experiments/nvidia-incident-modelling/kumo_pilot_v2'
def read(path):
 return json.loads(subprocess.check_output(SSH+['cat '+REMOTE+'/'+path],text=True))
while read('forecast_replay_queue.json').get('status')!='complete':time.sleep(15)
rows=[]
for kind in ['rising','benign']:
 views=read('robust_demo/'+kind+'/K_plus_chronos/forecast_views.json')
 assert [x['stage'] for x in views]==list(range(16))
 dump(EXP/'robust_demo'/kind/'K_plus_chronos'/'forecast_views.json',views)
 rows.extend({**x,'scenario':kind} for x in views)
unique={x['cache_key']:x for x in reversed(rows)}
# A cache hit retains the original native model duration in its manifest.
# Use the first execution of each unique input to measure fresh-origin work.
fresh=[x for x in unique.values() if x['forecast_and_projection_seconds']>=x['native_inference_seconds']]
result={'host':'Strix Halo','scenario_steps':len(rows),'unique_input_manifests':len(unique),'fresh_origins_measured':len(fresh),'native_unique_seconds':sum(x['native_inference_seconds'] for x in unique.values()),'actual_queue_forecast_projection_seconds':sum(x['forecast_and_projection_seconds'] for x in rows),'fresh_forecast_projection_median_seconds':float(np.median([x['forecast_and_projection_seconds'] for x in fresh])),'fresh_forecast_projection_p95_seconds':float(np.quantile([x['forecast_and_projection_seconds'] for x in fresh],.95)),'rows':rows}
dump(EXP/'replay_forecast_runtime.json',result)
print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
