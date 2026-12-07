"""Explicit point-in-time baseline features. This is intentionally auditable."""
from __future__ import annotations

from datetime import datetime,timezone
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from .io import DAY,HOUR,active_history,read_frame

METRICS=('error_rate','latency_p95_ms','cpu_percent','memory_percent')
FEATURES=('max_error_rate_6h','max_latency_p95_ms_6h','max_cpu_percent_6h','max_memory_percent_6h')


def reachable_pairs(tables,t):
    ca=active_history(tables['customer_app_history'],t).copy()
    aps=active_history(tables['app_service_history'],t).copy()
    dep=active_history(tables['service_dependencies'],t).copy()
    links=ca[['company_id','app_id','available_at_ms']].merge(
        aps[['app_id','service_id','available_at_ms']],on='app_id',suffixes=('_ca','_as'))
    links['map_available_at_ms']=np.maximum(links.available_at_ms_ca,links.available_at_ms_as)
    direct=links[['company_id','service_id','map_available_at_ms']]
    up=direct.merge(dep[['source_service_id','target_service_id','available_at_ms']],
                    left_on='service_id',right_on='source_service_id')
    extra=pd.DataFrame(dict(company_id=up.company_id,service_id=up.target_service_id,
                            map_available_at_ms=np.maximum(up.map_available_at_ms,up.available_at_ms)))
    pairs=pd.concat([direct,extra],ignore_index=True).groupby(['company_id','service_id'],sort=True,as_index=False).map_available_at_ms.max()
    counts=ca.groupby('company_id').app_id.nunique()
    return pairs,counts


def generate_features(out,config,progress=print):
    names=['companies','services','customer_app_history','app_service_history','service_dependencies','changes']
    tables={n:read_frame(out/'data/tables'/f'{n}.parquet') for n in names}
    companies=tables['companies'].company_id.to_numpy();services=tables['services'].service_id.to_numpy()
    ci=pd.Index(companies);si=pd.Index(services);nc=len(ci);ns=len(si)
    changes=tables['changes'];changes_service=si.get_indexer(changes.service_id)
    path=out/'data/features/customer_day.parquet';path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp');writer=None;rows=0;worst=0;empty=0
    last=config['days']-config['horizon_hours']//24
    try:
        for day in range(config['burn_in_days'],last+1):
            t=config['start_ms']+day*DAY
            pairs,app_counts=reachable_pairs(tables,t)
            cix=ci.get_indexer(pairs.company_id);six=si.get_indexer(pairs.service_id)
            if (cix<0).any() or (six<0).any():raise ValueError('unresolved reachability key')
            date=datetime.fromtimestamp((t-DAY)/1000,tz=timezone.utc).date().isoformat()
            m=read_frame(out/'data/telemetry'/f'day={date}'/'metrics.parquet')
            m=m[(m.timestamp_ms>t-6*HOUR)&(m.timestamp_ms<=t)&(m.available_at_ms<=t)]
            grouped=m.groupby('service_id')[list(METRICS)+['available_at_ms']].max().reindex(services)
            sv=grouped.available_at_ms.notna().to_numpy()
            known=np.nan_to_num(grouped.available_at_ms.to_numpy(float),nan=0).astype('int64')
            frame=pd.DataFrame(dict(row_id=[f'ROW-{i+1:06d}-{day:03d}' for i in range(nc)],
                                     company_id=companies,timestamp_ms=np.repeat(t,nc)))
            for name,col in zip(FEATURES,METRICS):
                values=np.nan_to_num(grouped[col].to_numpy(float),nan=-np.inf)
                result=np.full(nc,-np.inf)
                np.maximum.at(result,cix,values[six]);result[~np.isfinite(result)]=np.nan
                frame[name]=result.astype('float32')
            recent=(changes.executed_ms>t-DAY)&(changes.executed_ms<=t)&(changes.available_at_ms<=t)
            high=recent&(changes.risk_class=='high')
            planned=(changes.planned_start_ms>t)&(changes.planned_start_ms<=t+DAY)&(changes.announced_ms<=t)
            for name,mask in [('recent_change_count_24h',recent),('high_risk_change_count_24h',high),('known_planned_change_count_24h',planned)]:
                svc=np.bincount(changes_service[mask],minlength=ns)
                count=np.bincount(cix,weights=svc[six],minlength=nc)
                frame[name]=count.astype('int32')
            for mask,clock in [(recent,'available_at_ms'),(planned,'announced_ms')]:
                np.maximum.at(known,changes_service[mask],changes.loc[mask,clock].to_numpy('int64'))
            src=np.zeros(nc,dtype='int64')
            np.maximum.at(src,cix,np.maximum(known[six],pairs.map_available_at_ms.to_numpy('int64')))
            frame['source_max_available_at_ms']=src
            frame['app_count']=app_counts.reindex(companies,fill_value=0).to_numpy('int16')
            denom=np.bincount(cix,minlength=nc)
            observed=np.bincount(cix,weights=sv[six].astype(float),minlength=nc)
            frame['telemetry_coverage']=np.divide(observed,denom,out=np.zeros(nc),where=denom>0).astype('float32')
            frame['reachable_service_count']=denom.astype('int16')
            assert (src<=t).all(), 'future feature availability'
            table=pa.Table.from_pandas(frame,preserve_index=False)
            if writer is None:writer=pq.ParquetWriter(tmp,table.schema,compression='zstd',compression_level=3)
            writer.write_table(table,row_group_size=nc)
            rows+=nc;empty+=int((denom==0).sum());worst=max(worst,int(denom.max()))
            if day%10==0 or day==last:progress(f'features day {day}/{last}: cumulative rows={rows:,}',flush=True)
    finally:
        if writer is not None:writer.close()
    tmp.replace(path)
    return dict(rows=rows,empty_context_rows=empty,max_reachable_services=worst,feature_window_hours=6,upstream_hops=1)
