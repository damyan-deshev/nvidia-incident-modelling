"""Read all native Chronos-3 heads from one official aggregation forward pass.

Pinned 3.0.0 model.decode produces per-step quantiles and native sum/max/min
simultaneously. The public pipeline selects one of these. This observer retains
the already computed other outputs; weights and computation are unchanged.
Only valid for the explicitly disabled inference adjustments in design.json.
"""
import numpy as np
import torch

def native_outputs(pipeline, context, quantiles, kwargs):
    for key in ['symmetric_averaging','context_upsampling','trend_differencing','snap_integers','clip_nonnegative','cross_learning']:
        assert kwargs[key] is False, key
    assert kwargs['nan_context_fallback'] is None
    indices=[pipeline.quantiles.index(q) for q in quantiles]
    records=[]
    def observe(module, args, output):
        assert output.aggregate_preds is not None
        records.append({
            'steps':output.quantile_preds[:,indices,:24].transpose(1,2).detach().float().cpu().numpy(),
            'sum':output.aggregate_preds[:,0,0,indices].detach().float().cpu().numpy()[:,None,:],
            'max':output.aggregate_preds[:,0,1,indices].detach().float().cpu().numpy()[:,None,:],
        })
    handle=pipeline.model.register_forward_hook(observe)
    try:
        maximum,_=pipeline.predict_quantiles(context,prediction_length=24,quantile_levels=quantiles,context_length=168,aggregation='max',**kwargs)
    finally:
        handle.remove()
    n,v,_=context.shape
    out={key:np.concatenate([r[key] for r in records],axis=0).reshape(n,v,24 if key=='steps' else 1,len(quantiles)) for key in ['steps','max','sum']}
    assert np.array_equal(out['max'],np.stack([x.numpy() for x in maximum])), 'native batch ordering differs from official output'
    return out
