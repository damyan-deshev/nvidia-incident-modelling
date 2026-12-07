import json,time,numpy as np
from data import EXP,dump
from forecast import Forecaster,QUANTILES,SETTINGS
from native_outputs import native_outputs

paths=sorted((EXP/'chronos/cache').glob('*/manifest.json'))
assert paths
p=next(p.parent for p in paths if 'execution_path' not in json.loads(p.read_text()))
context=np.load(p/'inputs.npz')['context'];reference=np.load(p/'forecasts.npz')
f=Forecaster('cuda','float16');f.load()
kwargs={k:SETTINGS[k] for k in ['cross_learning','batch_size','symmetric_averaging','context_upsampling','trend_differencing','snap_integers','clip_nonnegative','nan_context_fallback']}
start=time.monotonic();out=native_outputs(f.pipeline,context,QUANTILES,kwargs);seconds=time.monotonic()-start
checks={k:{'max_absolute_difference':float(np.max(abs(out[k]-reference[k]))),'exact':bool(np.array_equal(out[k],reference[k]))} for k in out}
dump(EXP/'chronos/native_outputs_qualification.json',{'reference_cache':p.name,'services':len(context),'seconds':seconds,'original_seconds':json.loads((p/'manifest.json').read_text())['generation_seconds'],'checks':checks})
assert all(c['exact'] for c in checks.values()),checks
print(json.dumps({'seconds':seconds,'checks':checks}),flush=True)
