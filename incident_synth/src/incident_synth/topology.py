"""Fictional CRM, applications, CMDB, dependency and changing identity tables."""
from __future__ import annotations

import numpy as np
import pandas as pd
from .io import DAY, HOUR, normalize_history, rng_for, write_frame

REGIONS = np.array(['eu-west', 'eu-central', 'us-east', 'us-west', 'ap-south', 'ap-southeast'])


def _sf_id(index):
    # Fifteen-character synthetic Account ID plus Salesforce case-safe checksum.
    base = f'001SYN{index:09d}'
    chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ012345'
    suffix = ''.join(chars[sum((1 << j) if c.isupper() else 0 for j, c in enumerate(base[i:i+5]))]
                     for i in (0, 5, 10))
    return base + suffix


def _history(rows, columns):
    return normalize_history(pd.DataFrame(rows, columns=columns.split()))


def generate_topology(config):
    rng = rng_for(config, 'topology-v1')
    start, days = config['start_ms'], config['days']
    nc, na, ns, nh = (config[k] for k in ('n_companies', 'n_apps', 'n_services', 'n_hosts'))
    company = np.array([f'CO-{i+1:06d}' for i in range(nc)])
    app = np.array([f'APP-{i+1:05d}' for i in range(na)])
    service = np.array([f'SERVICE-{i+1:016X}' for i in range(ns)])
    host = np.array([f'HOST-{i+1:016X}' for i in range(nh)])
    ci = np.array([f'{i+1:032x}' for i in range(nh)])
    created = start - rng.integers(30, 2000, nc) * DAY
    prefixes = np.array(['Aster', 'Cedar', 'Northbank', 'Harbour', 'Quartz', 'Juniper', 'Silverline', 'Wren'])
    suffixes = np.array(['Systems', 'Works', 'Trading', 'Services', 'Labs', 'Partners', 'Group', 'Industries'])
    tiers = rng.choice(['standard', 'premium', 'enterprise'], nc, p=[.58, .29, .13])
    companies = pd.DataFrame(dict(company_id=company, sf_account_id=[_sf_id(i+1) for i in range(nc)],
        company_name=[f'{prefixes[i%8]} {suffixes[(i//8)%8]} {i+1:05d} (Synthetic)' for i in range(nc)],
        website=[f'co-{i+1:06d}.example.test' for i in range(nc)],
        industry=rng.choice(['finance','retail','logistics','technology','manufacturing','utilities','healthcare'],nc),
        region=rng.choice(REGIONS,nc), tier=tiers,
        annual_revenue_usd=np.round(rng.lognormal(np.log(12_000_000),1.6,nc),-3).astype('int64'),
        employee_count=np.maximum(10,rng.lognormal(np.log(350),1.1,nc)).astype('int32'),created_ms=created))
    teams=np.array([f'platform-team-{i%48+1:02d}' for i in range(na)])
    applications=pd.DataFrame(dict(app_id=app,app_name=[f'Synthetic Application {i+1:05d}' for i in range(na)],
        app_type=rng.choice(['api','web','batch','analytics','identity'],na,p=[.4,.25,.15,.15,.05]),
        business_criticality=rng.choice(['tier1','tier2','tier3'],na,p=[.25,.5,.25]),
        owning_team=teams,created_ms=np.repeat(start-365*DAY,na)))
    host_region=rng.choice(REGIONS,nh)
    hosts=pd.DataFrame(dict(host_id=host,ci_id=ci,hostname=[f'host-{i+1:05d}.example.test' for i in range(nh)],
        region=host_region,cloud=rng.choice(['aws','azure','private'],nh,p=[.42,.4,.18]),
        cpu_cores=rng.choice([8,16,32,64],nh),memory_gib=rng.choice([32,64,128,256],nh),
        created_ms=np.repeat(start-300*DAY,nh)))
    # Interleaved application frontends/backends make every app reachable.
    app_ix=np.arange(ns)%na
    tier=np.where(np.arange(ns)<na,'frontend','backend')
    host_ix=rng.integers(0,nh,ns)
    services=pd.DataFrame(dict(service_id=service,app_id=app[app_ix],host_id=host[host_ix],
        service_name=[f'svc-{i+1:05d}' for i in range(ns)],
        technology=rng.choice(['java','dotnet','python','nodejs','postgresql','redis'],ns),
        region=host_region[host_ix],tier=tier,created_ms=np.repeat(start-300*DAY,ns)))
    basecols='mapping_id company_id app_id valid_from_ms valid_to_ms available_at_ms usage_weight resilience valid_to_known_at_ms'
    rows=[]
    popularity=rng.lognormal(0,.8,na);popularity/=popularity.sum()
    for i,c in enumerate(company):
        k=int(rng.choice([1,2,3,4,5],p=[.12,.28,.31,.2,.09]))
        selected=rng.choice(na,min(k,na),replace=False,p=popularity)
        initial=set(map(int,selected))
        for j,a in enumerate(selected):
            usage=float(np.clip(rng.lognormal(0,.6),.15,5))
            resilience=float(rng.beta(2.0 if tiers[i]=='standard' else 4.0,3.0))
            base=(f'CA-{len(rows)+1:09d}',c,app[a],start-90*DAY,None,start-90*DAY,usage,resilience,None)
            rows.append(base)
            if j==0 and rng.random()<.14 and days>=8 and len(initial)<na:
                move=start+int(rng.uniform(.25,.78)*days*DAY)
                known=move+int(rng.exponential(.7)*HOUR)
                b=int(rng.integers(na))
                while b in initial:
                    b=int(rng.integers(na))
                old=list(rows[-1]);old[4]=move;old[8]=known;rows[-1]=tuple(old)
                rows.append((f'CA-{len(rows)+1:09d}',c,app[b],move,None,known,usage,resilience,None))
    customer_app=_history(rows,basecols)
    common='mapping_id app_id service_id valid_from_ms valid_to_ms available_at_ms valid_to_known_at_ms'
    app_service=_history([(f'AS-{i+1:08d}',app[app_ix[i]],s,start-90*DAY,None,start-90*DAY,None)
                          for i,s in enumerate(service)],common)
    rows=[]
    for i,s in enumerate(service):
        rows.append((f'SH-{len(rows)+1:08d}',s,host[host_ix[i]],start-90*DAY,None,start-90*DAY,None))
        if rng.random()<.10 and days>=8:
            move=start+int(rng.uniform(.2,.8)*days*DAY);known=move+int(rng.exponential(.5)*HOUR)
            old=list(rows[-1]);old[4]=move;old[6]=known;rows[-1]=tuple(old)
            h=int(rng.integers(nh-1));h+=h>=host_ix[i]
            rows.append((f'SH-{len(rows)+1:08d}',s,host[h],move,None,known,None))
    service_host=_history(rows,'mapping_id service_id host_id valid_from_ms valid_to_ms available_at_ms valid_to_known_at_ms')
    rows=[];backends=np.flatnonzero(tier=='backend')
    if len(backends)==0:backends=np.arange(ns)
    shared=backends[:max(2,min(len(backends),na//25))]
    for i,s in enumerate(service):
        candidates=[]
        if i<na and i+na<ns:candidates.append(i+na)
        if rng.random()<.38:
            candidates.append(int(rng.choice(shared)))
        for target in sorted(set(candidates)):
            if target==i:continue
            rows.append((f'DEP-{len(rows)+1:08d}',s,service[target],start-90*DAY,None,start-90*DAY,None))
    dependencies=_history(rows,'dependency_id source_service_id target_service_id valid_from_ms valid_to_ms available_at_ms valid_to_known_at_ms')
    rows=[(f'CE-{i+1:08d}',ci[i],host[i],'HOST',start-90*DAY,None,start-90*DAY,None) for i in range(nh)]
    host_to_ci=dict(zip(host,ci))
    for x in service_host.itertuples(index=False):
        rows.append((f'CE-{len(rows)+1:08d}',host_to_ci[x.host_id],x.service_id,'SERVICE',x.valid_from_ms,
                     x.valid_to_ms,x.available_at_ms,x.valid_to_known_at_ms))
    ci_map=_history(rows,'mapping_id ci_id entity_id entity_type valid_from_ms valid_to_ms available_at_ms valid_to_known_at_ms')
    cmdb=hosts.rename(columns={'ci_id':'sys_id','hostname':'name'}).copy()
    cmdb['sys_class_name']='cmdb_ci_server';cmdb['install_status']=1
    return dict(companies=companies,applications=applications,services=services,hosts=hosts,
                customer_app_history=customer_app,app_service_history=app_service,
                service_host_history=service_host,service_dependencies=dependencies,ci_entity_map=ci_map,cmdb_ci=cmdb)


def write_topology(out,config):
    tables=generate_topology(config)
    for name,frame in tables.items():write_frame(out/'data/tables'/f'{name}.parquet',frame)
    return {name:len(frame) for name,frame in tables.items()}
