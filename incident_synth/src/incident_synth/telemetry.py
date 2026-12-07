"""Hourly observations driven by noisy hidden episodes; no driver labels in output."""
from __future__ import annotations

from datetime import datetime,timezone
import numpy as np
import pandas as pd
from .io import DAY,HOUR,read_frame,rng_for,write_frame


def generate_telemetry(out,config,progress=print):
    services=read_frame(out/'data/tables/services.parquet')
    episodes=read_frame(out/'data/ground_truth/episodes.parquet')
    ids=services.service_id.to_numpy();ns=len(ids);index={s:i for i,s in enumerate(ids)}
    rng=rng_for(config,'telemetry-profile-v1')
    request_base=rng.lognormal(np.log(1600),.7,ns)
    latency_base=rng.lognormal(np.log(155),.45,ns)
    cpu_base=rng.uniform(14,48,ns);memory_base=rng.uniform(27,65,ns)
    error_base=rng.lognormal(np.log(.0018),.6,ns)
    phase=rng.uniform(-1.5,1.5,ns)
    step=int(config['step_minutes']*60_000);slots=DAY//step
    ep=episodes.copy();ep['svc_ix']=ep.service_id.map(index)
    total=0;missing=0;gaps=0;late=0
    for day in range(config['days']):
        rng=rng_for(config,f'telemetry-day-{day}-v1')
        begin=config['start_ms']+day*DAY
        times=begin+np.arange(1,slots+1,dtype=np.int64)*step
        hour=(times%DAY)/HOUR
        diurnal=.78+.30*np.sin((hour[None,:]-8+phase[:,None])*np.pi/12)
        weekday=datetime.fromtimestamp(begin/1000,tz=timezone.utc).weekday()
        weekly=.83 if weekday>=5 else 1.0
        load=np.maximum(.1,diurnal*weekly*rng.lognormal(0,.08,(ns,slots)))
        requests=rng.poisson(request_base[:,None]*load).astype('int32')
        error=np.clip(error_base[:,None]*rng.lognormal(0,.5,(ns,slots))+.0015*np.maximum(load-1,0),0,1)
        latency=latency_base[:,None]*(.75+.3*load)*rng.lognormal(0,.09,(ns,slots))
        cpu=np.broadcast_to(cpu_base[:,None],(ns,slots)).copy()+15*(load-.8)+rng.normal(0,3,(ns,slots))
        memory=np.broadcast_to(memory_base[:,None],(ns,slots)).copy()+rng.normal(0,2,(ns,slots))
        current=ep[(ep.precursor_start_ms<begin+DAY)&(ep.end_ms>begin)]
        for e in current.itertuples(index=False):
            pre=(times>e.precursor_start_ms)&(times<e.onset_ms)
            active=(times>=e.onset_ms)&(times<e.end_ms)
            ramp=np.zeros(slots)
            if e.onset_ms>e.precursor_start_ms:
                ramp[pre]=((times[pre]-e.precursor_start_ms)/(e.onset_ms-e.precursor_start_ms))**1.3
            # Hourly collection is a lossy observation; short failures can be missed.
            signal=e.strength*(.35*ramp+active.astype(float))*rng.lognormal(0,.16,slots)
            i=int(e.svc_ix)
            if e.scenario=='capacity':
                cpu[i]+=signal*38;memory[i]+=signal*19;latency[i]+=signal*480;error[i]+=signal*.045
            elif e.scenario=='sudden':
                cpu[i]+=signal*13;memory[i]+=signal*8;latency[i]+=signal*670;error[i]+=signal*.12
            else:
                cpu[i]+=signal*22;memory[i]+=signal*11;latency[i]+=signal*560;error[i]+=signal*.075
        error=np.clip(error,0,1);cpu=np.clip(cpu,0,100);memory=np.clip(memory,0,100)
        measurements=[requests.astype('float32'),error.astype('float32'),latency.astype('float32'),cpu.astype('float32'),memory.astype('float32')]
        for a in measurements[1:]:
            absent=rng.random(a.shape)<.004
            missing+=int(absent.sum());a[absent]=np.nan
        n=ns*slots;stamp=np.tile(times,ns)
        delay=(rng.lognormal(np.log(2.7),.7,n)*60_000).astype('int64')
        delayed=rng.random(n)<.012
        delay[delayed]+=rng.integers(HOUR,7*HOUR,delayed.sum());late+=int(delayed.sum())
        frame=pd.DataFrame(dict(telemetry_id=[f'TM-{i+1:06d}-{day*slots+j+1:05d}' for i in range(ns) for j in range(slots)],
            service_id=np.repeat(ids,slots),timestamp_ms=stamp,available_at_ms=stamp+delay,
            request_count=measurements[0].ravel().astype('int32'),error_rate=measurements[1].ravel(),
            latency_p95_ms=measurements[2].ravel(),cpu_percent=measurements[3].ravel(),memory_percent=measurements[4].ravel()))
        keep=rng.random(n)>=.002
        gaps+=int((~keep).sum());frame=frame.loc[keep].reset_index(drop=True)
        date=datetime.fromtimestamp(begin/1000,tz=timezone.utc).date().isoformat()
        write_frame(out/'data/telemetry'/f'day={date}'/'metrics.parquet',frame)
        total+=len(frame)
        if day%10==0 or day==config['days']-1:progress(f'telemetry day {day+1}/{config["days"]}: cumulative rows={total:,}',flush=True)
    return dict(rows=total,metric_values_nominal=total*5,null_metric_values=missing,dropped_rows=gaps,delayed_rows=late,partitions=config['days'])
