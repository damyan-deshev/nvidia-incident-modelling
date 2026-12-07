"""Fictional CRM/CMDB CSV exports and explicit internal schema-drift snapshots."""
from __future__ import annotations

import gzip,io,json
from .io import DAY,active_history,read_frame,dump_json


def _csv(path,frame):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with tmp.open('wb') as file,gzip.GzipFile(filename='',fileobj=file,mode='wb',mtime=0,compresslevel=3) as z:
        with io.TextIOWrapper(z,encoding='utf-8',newline='') as text:frame.to_csv(text,index=False,lineterminator='\n')
    tmp.replace(path)


def generate_exports(out,config):
    companies=read_frame(out/'data/tables/companies.parquet')
    crm=companies.rename(columns={'sf_account_id':'Id','company_name':'Name','industry':'Industry',
        'annual_revenue_usd':'AnnualRevenue','employee_count':'NumberOfEmployees','website':'Website'})
    crm=crm[['Id','Name','Industry','AnnualRevenue','NumberOfEmployees','Website','company_id','tier','region']]
    _csv(out/'raw/crm/accounts.csv.gz',crm)
    cmdb=read_frame(out/'data/tables/cmdb_ci.parquet')
    _csv(out/'raw/cmdb/cmdb_ci.csv.gz',cmdb)
    ca=read_frame(out/'data/tables/customer_app_history.parquet')
    aps=read_frame(out/'data/tables/app_service_history.parquet')
    sh=read_frame(out/'data/tables/service_host_history.parquet')
    hosts=read_frame(out/'data/tables/hosts.parquet')
    reports={}
    for version,day in [('v1',0),('v2',config['days']//2)]:
        t=config['start_ms']+day*DAY
        client=active_history(ca,t)[['mapping_id','company_id','app_id','available_at_ms']].copy()
        app_host=active_history(aps,t)[['app_id','service_id']].merge(
            active_history(sh,t)[['service_id','host_id']],on='service_id').merge(hosts[['host_id','ci_id']],on='host_id')
        app_ci=app_host[['app_id','ci_id']].drop_duplicates().sort_values(['app_id','ci_id'])
        if version=='v1':
            filename='client_application.csv.gz';target='application_machine.csv.gz'
            client=client.rename(columns={'company_id':'client_id','app_id':'application_id'})
            app_ci=app_ci.rename(columns={'app_id':'application_id','ci_id':'cmdb_ci_id'})
        else:
            filename='account_app_links.csv.gz';target='app_ci_links.csv.gz'
            client=client.rename(columns={'mapping_id':'relationship_key','company_id':'account_key',
                'app_id':'app_key','available_at_ms':'ingested_at_ms'})
            app_ci=app_ci.rename(columns={'app_id':'app_key','ci_id':'configuration_item_sys_id'})
        directory=out/'raw/internal_mapping'/version
        _csv(directory/filename,client);_csv(directory/target,app_ci)
        schema=dict(schema_version=version,as_of_ms=t,synthetic_only=True,
            customer_apps=dict(file=filename,rows=len(client),columns={c:str(d) for c,d in client.dtypes.items()}),
            application_cis=dict(file=target,rows=len(app_ci),columns={c:str(d) for c,d in app_ci.dtypes.items()}),
            note='Current as-known snapshot at this cutoff. Schema drift is intentional; these are ordinary CSV exports, not vendor API responses.')
        dump_json(directory/'schema.json',schema);reports[version]=schema
    result=dict(crm_accounts=len(crm),cmdb_cis=len(cmdb),internal_snapshots=reports,
                certification='CSV exports only; no claim of Salesforce/ServiceNow API compatibility')
    dump_json(out/'reports/auxiliary_exports.json',result)
    return result
