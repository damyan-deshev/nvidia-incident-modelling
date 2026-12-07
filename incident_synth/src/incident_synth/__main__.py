"""Generate and validate the local lab with restartable, checksummed stages."""
from __future__ import annotations

import argparse,json,sys,time
from pathlib import Path
from .io import assert_config,config_hash,dump_json,sha256,read_frame,write_frame

STAGES=['topology','events','telemetry','labels','features','raw','exports','validate','benchmark','manifest']


def file_inventory(out):
    result=[]
    for path in sorted(out.rglob('*')):
        if not path.is_file() or '.state' in path.parts or path.suffix=='.tmp' or path in (out/'manifest.json',out/'STATUS.json'):continue
        entry=dict(path=str(path.relative_to(out)),bytes=path.stat().st_size,sha256=sha256(path))
        if path.suffix=='.parquet':
            import pyarrow.parquet as pq
            meta=pq.ParquetFile(path)
            entry['rows']=meta.metadata.num_rows
            entry['columns']=meta.schema_arrow.names
        result.append(entry)
    return result


def run_stage(stage,out,config):
    if stage=='topology':
        from .topology import write_topology
        return write_topology(out,config)
    if stage=='events':
        from .events import generate_events
        names=['companies','applications','services','hosts','customer_app_history','app_service_history','service_host_history','service_dependencies','ci_entity_map']
        tables={name:read_frame(out/'data/tables'/f'{name}.parquet') for name in names}
        result=generate_events(config,tables)
        for name,frame in result.items():
            area='tables' if name=='changes' else 'outcomes' if name=='customer_impacts' else 'ground_truth'
            write_frame(out/'data'/area/f'{name}.parquet',frame)
        return {name:len(frame) for name,frame in result.items()}
    if stage=='telemetry':
        from .telemetry import generate_telemetry
        return generate_telemetry(out,config)
    if stage=='labels':
        from .labels import generate_labels
        return generate_labels(out,config)
    if stage=='features':
        from .features import generate_features
        return generate_features(out,config)
    if stage=='raw':
        from .formats import write_source_formats
        return write_source_formats(out,config)
    if stage=='exports':
        from .exports import generate_exports
        return generate_exports(out,config)
    if stage=='validate':
        from .validate import validate_dataset
        result=validate_dataset(out,config,deep=True)
        dump_json(out/'reports/validation.json',result)
        if result.get('passed') is False or result.get('status') in ('failed','FAIL'):
            raise RuntimeError('dataset validation failed; inspect reports/validation.json')
        return result
    if stage=='benchmark':
        from .benchmark import run_benchmark
        result=run_benchmark(out,config)
        dump_json(out/'reports/benchmark.json',result)
        return result
    if stage=='manifest':
        files=file_inventory(out)
        result=dict(schema_version=config['schema_version'],seed=config['seed'],config_hash=config_hash(config),
                    synthetic_only=True,real_predictive_accuracy_claimed=False,config=config,
                    files=files,total_bytes=sum(x['bytes'] for x in files),total_files=len(files))
        dump_json(out/'manifest.json',result)
        return dict(total_files=result['total_files'],total_bytes=result['total_bytes'])
    raise ValueError(stage)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['generate','verify'])
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--stages',default=','.join(STAGES))
    args=parser.parse_args(argv);config=json.loads(args.config.read_text());assert_config(config)
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    ch=config_hash(config);cfg=out/'config.json'
    if cfg.exists() and config_hash(json.loads(cfg.read_text()))!=ch:raise SystemExit('Output config mismatch; choose another directory')
    dump_json(cfg,config)
    if args.command=='verify':
        manifest=json.loads((out/'manifest.json').read_text())
        failures=[]
        for entry in manifest['files']:
            p=out/entry['path']
            if not p.exists() or sha256(p)!=entry['sha256']:failures.append(entry['path'])
        print(json.dumps(dict(verified_files=len(manifest['files']),failed=failures),indent=2))
        return 1 if failures else 0
    selected=args.stages.split(',')
    if any(s not in STAGES for s in selected):raise SystemExit('Unknown stage')
    for stage in selected:
        marker=out/'.state'/f'{stage}.json'
        if marker.exists():
            state=json.loads(marker.read_text())
            if not args.resume:raise SystemExit(f'Stage {stage} already exists. Use --resume or new output.')
            if state['config_hash']!=ch:raise SystemExit('Stage config mismatch')
            for file in state['outputs']:
                p=out/file['path']
                if not p.exists() or p.stat().st_size!=file['bytes'] or sha256(p)!=file['sha256']:
                    raise SystemExit(f'Completed stage has missing/corrupt output: {p}')
            print(f'REUSE {stage}',flush=True);continue
        before={str(p.relative_to(out)):(p.stat().st_size,p.stat().st_mtime_ns) for p in out.rglob('*') if p.is_file()}
        started=time.monotonic();print(f'START {stage}',flush=True)
        result=run_stage(stage,out,config)
        outputs=[]
        for p in sorted(out.rglob('*')):
            if not p.is_file() or '.state' in p.parts or p.suffix=='.tmp':continue
            rel=str(p.relative_to(out));stat=(p.stat().st_size,p.stat().st_mtime_ns)
            if before.get(rel)!=stat:outputs.append(dict(path=rel,bytes=stat[0],sha256=sha256(p)))
        dump_json(marker,dict(stage=stage,config_hash=ch,result=result,outputs=outputs))
        dump_json(out/'STATUS.json',dict(stage_completed=stage,remaining=STAGES[STAGES.index(stage)+1:],config_hash=ch))
        print(f'DONE {stage} seconds={time.monotonic()-started:.1f} outputs={len(outputs)}',flush=True)
    return 0


if __name__=='__main__':sys.exit(main())
