"""Transfer the accepted bounded replay and start its numerical forecasts."""
import json,time,subprocess,shlex
from data import EXP,dump
SSH=['ssh','-i','/Users/damyandeshev/.ssh/ariadne_192_168_1_117_ed25519','-o','BatchMode=yes','deshev@192.168.1.117'];REMOTE='/home/deshev/experiments/nvidia-incident-modelling';DEST=REMOTE+'/kumo_pilot_v2'
while not (EXP/'robust_demo_ready.json').exists():time.sleep(5)
for kind in ['rising','benign']:
 t=json.loads((EXP/'robust_demo'/kind/'K_base/trace.json').read_text());assert len(t)==16 and all(not x['monitor_alert'] for x in t)
 if kind=='rising':assert any(x['alert'] for x in t) and not t[0]['alert'] and not t[-1]['alert']
 else:assert not any(x['alert'] for x in t)
subprocess.run(SSH+['mkdir -p '+DEST+'/robust_discovery '+DEST+'/robust_scenario_receipts '+DEST+'/monitoring'],check=True)
rsync=['rsync','-a','-e',shlex.join(SSH[:-1])]
files=['data.py','forecast.py','native_outputs.py','moving_replay.py','robust_monitoring.py','monitoring.py','forecast_replay_queue.py','robust_candidate.json','design.json']
subprocess.run(rsync+[str(EXP/n) for n in files]+[SSH[-1]+':'+DEST+'/'],check=True)
for source,target in [('robust_discovery/normal_receipts.parquet','robust_discovery/'),('robust_scenario_receipts/','robust_scenario_receipts/'),('monitoring/robust_demo_policy.json','monitoring/')]:subprocess.run(rsync+[str(EXP/source)+('/' if source.endswith('/') else ''),SSH[-1]+':'+DEST+'/'+target],check=True)
command='cd '+REMOTE+' && . .venv/bin/activate && PYTHONUNBUFFERED=1 python kumo_pilot_v2/forecast_replay_queue.py > kumo_pilot_v2/logs/forecast-replay-queue.log 2>&1'
subprocess.run(SSH+['podman exec -d strix-halo-llm-finetuning sh -lc '+shlex.quote(command)],check=True)
dump(EXP/'robust_forecasts_started.json',{'started':True,'remote':DEST,'case':json.loads((EXP/'robust_candidate.json').read_text())['customer_id']})
