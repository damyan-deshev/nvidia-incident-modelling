"""Resumable finalization after training and remote forecast generation."""
import json,subprocess,sys,time
from data import EXP,dump

def run(script,*args):
 dump(EXP/'finalization.json',{'status':'running','step':script,'args':list(args)})
 with (EXP/'logs'/('final-'+script.replace('.py','')+'-'+('-'.join(args).replace('/','_'))+'.log')).open('w') as f:
  subprocess.run([sys.executable,str(EXP/script),*args],stdout=f,stderr=subprocess.STDOUT,check=True)
while True:
 try:ready=json.loads((EXP/'training_queue.json').read_text())['status']=='complete'
 except Exception:ready=False
 if ready:break
 dump(EXP/'finalization.json',{'status':'waiting_for_training'});time.sleep(15)
for arm in ['K_base','K_base_seed20261205','K_base_seed20261206','K_plus_chronos','K_plus_chronos_seed20261205','K_plus_chronos_seed20261206']:run('validate.py','--arm',arm)
run('compare.py')
while True:
 try:ready=json.loads((EXP/'forecast_sync.json').read_text())['replay_ready']
 except Exception:ready=False
 if ready:break
 dump(EXP/'finalization.json',{'status':'waiting_for_replay_forecasts'});time.sleep(15)
run('moving_replay.py','--arm','K_plus_chronos','--robust')
run('moving_replay.py','--arm','K_plus_chronos','--robust','--control')
run('audit_forecasts.py');run('audit_robust_replay.py');run('replay_controls.py');run('build_robust_payload.py');run('report.py')
dump(EXP/'finalization.json',{'status':'complete'})
