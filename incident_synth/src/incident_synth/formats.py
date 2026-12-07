"""Offline, deterministic projections into classic Dynatrace and Splunk HEC shapes."""

from __future__ import annotations

import gzip
import json
from bisect import bisect_right
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd
from .io import DAY as DAY_MS, active_history, dump_json, read_frame

METRICS = ("request_count", "error_rate", "latency_p95_ms", "cpu_percent", "memory_percent")
METRIC_PREFIX = "custom:synthetic.service."
# Index, source, sourcetype.
LOG_STREAMS = (
    ("application", "/var/log/service/application.json", "synthetic:application:json"),
    ("edge", "/var/log/proxy/access.log", "synthetic:proxy:access"),
    ("infrastructure", "syslog:host-agent", "synthetic:host:syslog"),
    ("change_audit", "change-control:execution", "synthetic:change:audit"),
)
ENCODER = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@contextmanager
def _json_lines(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".export-", delete=False)
    tmp = Path(file.name)
    try:
        with file, gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0, compresslevel=2) as archive:
            def write(obj):
                archive.write((ENCODER.encode(obj) + "\n").encode("utf-8"))
            yield write
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _utc_date(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date().isoformat()


def _frame(out, name, area="tables"):
    return read_frame(out / "data" / area / (name + ".parquet"))


def _tag(key, value):
    return dict(context="CONTEXTLESS", key=key, value=str(value),
                stringRepresentation=f"{key}:{value}")


def _write_entities(out, config, services, hosts, placements):
    directory = out / "raw/dynatrace/entities"
    stop = config["start_ms"] + config["days"] * DAY_MS
    final_hosts = active_history(placements, stop - 1).sort_values("valid_from_ms").set_index("service_id").host_id.to_dict()
    final_apps = active_history(_frame(out, "app_service_history"), stop - 1).set_index("service_id").app_id.to_dict()
    deps = active_history(_frame(out, "service_dependencies"), stop - 1)
    calls = deps.groupby("source_service_id").target_service_id.agg(lambda x: sorted(set(x))).to_dict()
    apps = _frame(out, "applications")
    counts = {}
    files = 0
    for kind, frame, pk, name, tag_columns in (
        ("APPLICATION", apps, "app_id", "app_name", ("app_id", "owning_team", "app_type")),
        ("HOST", hosts, "host_id", "hostname", ("host_id", "ci_id", "region", "cloud")),
        ("SERVICE", services, "service_id", "service_name", ("service_id", "region", "technology", "tier")),
    ):
        entities = []
        for row in frame.sort_values(pk).itertuples(index=False):
            canonical = getattr(row, pk)
            eid = "APPLICATION-%016X" % int(canonical.split("-")[-1]) if kind == "APPLICATION" else canonical
            tags = [_tag(col, getattr(row, col)) for col in tag_columns]
            ent = dict(entityId=eid, type=kind, displayName=getattr(row, name),
                       firstSeenTms=int(row.created_ms), lastSeenTms=stop - 1, tags=tags)
            if kind == "SERVICE":
                if canonical in final_apps:
                    tags.append(_tag("app_id", final_apps[canonical]))
                if canonical in final_hosts:
                    tags.append(_tag("host_id", final_hosts[canonical]))
                if canonical in calls:
                    ent["fromRelationships"] = {"calls": [dict(type="SERVICE", id=s) for s in calls[canonical]]}
            entities.append(ent)
        counts[kind] = len(entities)
        for offset in range(0, len(entities), 400):
            page = offset // 400
            next_key = f"{kind}-{page + 1:04d}" if offset + 400 < len(entities) else None
            dump_json(directory / f"{kind}-{page:04d}.json", dict(
                totalCount=len(entities), pageSize=400, nextPageKey=next_key,
                entities=entities[offset:offset + 400]))
            files += 1
    return counts, files


def _problems(out, config, services):
    src = _frame(out, "incidents", "ground_truth")
    names = services.set_index("service_id").service_name.to_dict()
    start = config["start_ms"]
    stop = start + DAY_MS * config["days"]
    rows = []
    for row in src.itertuples(index=False):
        open_at = max(int(row.available_at_ms), int(row.detected_ms))
        sid = row.root_service_id
        service = dict(entityId=dict(type="SERVICE", id=sid), name=names[sid])
        symptom = row.title.partition(" on ")[0]
        severity = {
            "Elevated error rate": "ERROR", "Request failures": "ERROR",
            "Request latency increase": "PERFORMANCE", "Service degradation": "PERFORMANCE",
            "Intermittent service disruption": "AVAILABILITY",
        }.get(symptom, "CUSTOM_ALERT")
        common = dict(problemId=row.incident_id, displayId="P-" + str(row.incident_id),
                      title=row.title, impactLevel="SERVICES",
                      severityLevel=severity, startTime=int(row.detected_ms),
                      affectedEntities=[service])
        if start <= open_at < stop:
            rows.append((open_at, row.incident_id, "OPEN", dict(common, status="OPEN", endTime=-1)))
        if pd.notna(row.end_ms):
            end_ms = int(row.end_ms)
            close_at = max(open_at + 1, end_ms)
            if start <= close_at < stop:
                rows.append((close_at, row.incident_id, "CLOSED",
                             dict(common, status="CLOSED", endTime=end_ms)))
    directory = out / "raw/dynatrace/problems"
    with _json_lines(directory / "lifecycle.jsonl.gz") as emit:
        provenance = []
        for available_at, pid, status, snapshot in sorted(rows, key=lambda x: x[:3]):
            emit(dict(totalCount=1, pageSize=1, nextPageKey=None, problems=[snapshot], warnings=[]))
            provenance.append(dict(problem_id=pid, status=status, available_at_ms=available_at))
    dump_json(directory / "availability.json", provenance)
    return len(rows)


def _values(data):
    if not pd.isna(data).any():
        return data.tolist()
    return [None if pd.isna(n) else n for n in data.tolist()]


def _metrics(directory, data, step, relative_source):
    sorted_data = data.sort_values(["service_id", "timestamp_ms"], kind="stable")
    groups = sorted_data.groupby("service_id", sort=False).indices
    ids = list(groups)
    times = sorted_data.timestamp_ms.to_numpy()
    values = {m: sorted_data[m].to_numpy() for m in METRICS}
    pages = 0
    with _json_lines(directory / "query.jsonl.gz") as emit:
        for i in range(0, len(ids), 128):
            batch = ids[i:i + 128]
            result = [{"metricId": METRIC_PREFIX + col, "data": []} for col in METRICS]
            for sid in batch:
                positions = groups[sid]
                loc = slice(positions[0], positions[-1] + 1)
                stamp = times[loc].tolist()
                dims = {"dt.entity.service": sid}
                for series, col in zip(result, METRICS):
                    series["data"].append(dict(dimensionMap=dims, dimensions=[sid],
                                               timestamps=stamp, values=_values(values[col][loc])))
            emit(dict(totalCount=len(batch), nextPageKey=None, resolution=f"{step}m", result=result))
            pages += 1
    dump_json(directory / "provenance.json", dict(
        normalized_file=relative_source, unique_row_key=["service_id", "timestamp_ms"],
        join={"service_id": "dimensionMap.dt.entity.service", "timestamp_ms": "timestamps[i]"},
        availability_column="available_at_ms", id_column="telemetry_id",
        series_count=len(ids) * len(METRICS), telemetry_rows=len(data), metric_points=len(data) * len(METRICS)))
    return pages


def _host_timeline(placements):
    timelines = {}
    for sid, group in placements.sort_values("valid_from_ms").groupby("service_id", sort=False):
        ends = [None if pd.isna(v) else int(v) for v in group.valid_to_ms]
        timelines[sid] = (group.valid_from_ms.tolist(), ends, group.host_id.tolist())
    return timelines


def _host_at(sid, when, timelines, names):
    starts, ends, ids = timelines[sid]
    idx = bisect_right(starts, when) - 1
    if idx < 0 or (ends[idx] is not None and when >= ends[idx]):
        return "unmapped.example.test"
    return names[ids[idx]]


def _hec(stream, when, host, fields, event):
    index, source, sourcetype = LOG_STREAMS[stream]
    return dict(time=when / 1000, host=host, source=source, sourcetype=sourcetype,
                index=index, fields=fields, event=event)


def _base_logs(data, config, day_num, timelines, hosts):
    size = int(config["logs_per_day"])
    if size == 0:
        return
    start = config["start_ms"] + day_num * DAY_MS
    step = config["step_minutes"] * 60_000
    ends = data.timestamp_ms.to_numpy(dtype=np.int64)
    # A sampled log occurs inside its source interval, including the last millisecond.
    eligible = np.flatnonzero((ends > start) & (ends - step < start + DAY_MS))
    if not len(eligible):
        raise ValueError(f"No telemetry window overlaps day {day_num} to support base logs")
    rng = np.random.default_rng(np.random.SeedSequence([config["seed"], 60371, day_num]))
    sampled = rng.choice(eligible, size=size, replace=True)
    lo = np.maximum(ends[sampled] - step, start)
    hi = np.minimum(ends[sampled], start + DAY_MS)
    times = rng.integers(lo, hi)
    streams = rng.choice(3, size=size, p=[.48, .34, .18])
    draws = rng.random(size)
    jitter = rng.uniform(.12, 1.15, size)
    delays = rng.integers(30, 20000, size=size)
    selected = data.iloc[sampled].reset_index(drop=True)
    columns = {c: selected[c].to_numpy() for c in (
        "service_id", "telemetry_id", "available_at_ms", "error_rate", "latency_p95_ms",
        "cpu_percent", "memory_percent")}
    error_rates = selected.error_rate.to_numpy(dtype=np.float64, na_value=0.0)
    failures = draws < np.clip(.009 + 2. * np.nan_to_num(error_rates), 0., .95)
    for idx in np.argsort(times, kind="stable"):
        when = int(times[idx])
        sid = columns["service_id"][idx]
        host = _host_at(sid, when, timelines, hosts)
        stream = int(streams[idx])
        fields = dict(synthetic_event_id=f"LOG-{day_num:04d}-{idx:08d}", service_id=sid,
                      telemetry_id=columns["telemetry_id"][idx],
                      synthetic_available_at_ms=max(when + int(delays[idx]), int(columns["available_at_ms"][idx])))
        fail = failures[idx]
        if stream == 2:
            resource = "cpu" if idx % 2 == 0 else "memory"
            value = columns[resource + "_percent"][idx]
            value_text = "unknown" if pd.isna(value) else f"{value:.2f}"
            priority = 12 if value > 85 else 14
            stamp = datetime.fromtimestamp(when / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            event = f"<{priority}>1 {stamp} {host} host-agent - RESOURCE - {resource}_percent={value_text} service={sid}"
        else:
            p95 = columns["latency_p95_ms"][idx]
            latency = None if pd.isna(p95) else round(float(p95) * jitter[idx], 2)
            status = 503 if fail else 200
            if stream == 0:
                event = dict(level="ERROR" if fail else "INFO",
                             message="upstream request failed" if fail else "request completed",
                             http_status=status, duration_ms=latency)
            else:
                duration = "-" if latency is None else str(latency)
                event = f'GET /v1/operations/{idx % 13} HTTP/1.1 status={status} duration_ms={duration} service={sid}'
        yield stream, when, _hec(stream, when, host, fields, event)


def _write_logs(out, config, day, date, data, changes, timelines, hosts):
    start = config["start_ms"] + day * DAY_MS
    audit = changes[(changes.executed_ms >= start) & (changes.executed_ms < start + DAY_MS)]
    counts = [0] * len(LOG_STREAMS)
    first, last = [None] * len(counts), [None] * len(counts)
    with ExitStack() as stack:
        buckets = [out / "raw/splunk" / spec[0] / ("bucket_" + date) for spec in LOG_STREAMS]
        writers = [stack.enter_context(_json_lines(bucket / "events.jsonl.gz")) for bucket in buckets]
        def record(stream, when, envelope):
            writers[stream](envelope)
            if counts[stream] == 0:
                first[stream] = when
            last[stream] = when
            counts[stream] += 1
        for stream, when, envelope in _base_logs(data, config, day, timelines, hosts):
            record(stream, when, envelope)
        for row in audit.sort_values(["executed_ms", "change_id"]).itertuples(index=False):
            when = int(row.executed_ms)
            fields = dict(synthetic_event_id="AUDIT-" + row.change_id, change_id=row.change_id,
                          service_id=row.service_id, synthetic_available_at_ms=int(row.available_at_ms))
            event = dict(action="change_executed", change_type=row.change_type, risk_class=row.risk_class,
                         rollout_fraction=float(row.rollout_fraction), team=row.team)
            record(3, when, _hec(3, when, _host_at(row.service_id, when, timelines, hosts), fields, event))
    for ix, bucket in enumerate(buckets):
        index, _, sourcetype = LOG_STREAMS[ix]
        dump_json(bucket / "manifest.json", dict(
            format="splunk-hec-jsonl-gzip", index=index, sourcetype=sourcetype, utc_date=date,
            file="events.jsonl.gz", records=counts[ix], first_event_ms=first[ix], last_event_ms=last[ix]))
    return counts


def write_source_formats(output_dir: Path, config: dict) -> dict:
    """Write all vendor-shaped exports; memory use scales with one telemetry day."""
    out = Path(output_dir)
    services, hosts, placements, changes = (
        _frame(out, name) for name in ("services", "hosts", "service_host_history", "changes"))
    entity_counts, entity_files = _write_entities(out, config, services, hosts, placements)
    problem_states = _problems(out, config, services)
    timelines = _host_timeline(placements)
    hostnames = hosts.set_index("host_id").hostname.to_dict()
    totals = [0] * len(LOG_STREAMS)
    rows = 0
    queries = 0
    for day in range(config["days"]):
        date = _utc_date(config["start_ms"] + day * DAY_MS)
        source = f"data/telemetry/day={date}/metrics.parquet"
        data = read_frame(out / source)
        directory = out / "raw/dynatrace/metrics" / f"day={date}"
        queries += _metrics(directory, data, config["step_minutes"], source)
        counts = _write_logs(out, config, day, date, data, changes, timelines, hostnames)
        totals = [a + b for a, b in zip(totals, counts)]
        rows += len(data)
    summary = dict(entity_counts=entity_counts, entity_pages=entity_files, problem_states=problem_states,
                   telemetry_rows=rows, metric_points=rows * len(METRICS), metric_query_responses=queries,
                   hec_events=sum(totals), base_log_events=sum(totals[:3]), audit_events=totals[3],
                   hec_buckets=config["days"] * len(LOG_STREAMS),
                   events_by_index=dict(zip((spec[0] for spec in LOG_STREAMS), totals)))
    dump_json(out / "raw/source_manifest.json", summary)
    return summary
