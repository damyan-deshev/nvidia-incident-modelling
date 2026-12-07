"""Independent relational, temporal, target, and source-format audits."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import duckdb
import pandas as pd

from .benchmark import FEATURES

DAY = 86_400_000
HOUR = 3_600_000
METRICS = ("request_count", "error_rate", "latency_p95_ms", "cpu_percent", "memory_percent")
TABLES = {
    "companies": "company_id", "applications": "app_id", "services": "service_id", "hosts": "host_id",
    "customer_app_history": "mapping_id", "app_service_history": "mapping_id", "service_host_history": "mapping_id",
    "service_dependencies": "dependency_id", "ci_entity_map": "mapping_id", "changes": "change_id", "cmdb_ci": "sys_id",
}
TRUTH = {"episodes": "episode_id", "incidents": "incident_id", "change_outcomes": "change_id", "exposures": None}
HISTORIES = {
    "customer_app_history": "company_id, app_id", "app_service_history": "service_id",
    "service_host_history": "service_id", "service_dependencies": "source_service_id, target_service_id",
    "ci_entity_map": "entity_id",
}


def _quote(path):
    return "'" + str(path).replace("'", "''") + "'"


class _Audit:
    def __init__(self, con):
        self.con = con
        self.checks = {}
        self.details = {}

    def record(self, name, violations):
        self.checks[name] = int(violations)

    def sql(self, name, query):
        self.record(name, self.con.execute(query).fetchone()[0])

    def bad(self, name, table, predicate):
        self.sql(name, f"SELECT count(*) FROM {table} WHERE {predicate}")

    def fk(self, child, ckey, parent, pkey, nullable=False):
        condition = f" WHERE c.{ckey} IS NOT NULL" if nullable else ""
        self.sql(f"fk.{child}.{ckey}.{parent}", f"SELECT count(*) FROM {child} c ANTI JOIN {parent} p ON c.{ckey}=p.{pkey}" + condition)


def _tables(audit, paths, primary, config):
    con = audit.con
    counts = {}
    for table, path in paths.items():
        con.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet({_quote(path)}, hive_partitioning=false)")
        # Unique telemetry identifiers require a global test even when the data is daily-partitioned.
        pk = primary.get(table)
        if pk:
            rows, unique = con.execute(f"SELECT count(*), count(distinct {pk}) FROM {table}").fetchone()
            audit.record(f"pk.{table}", rows - unique)
        else:
            rows = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        counts[table] = rows
    audit.details["rows"] = counts
    for table, key in (("companies", "n_companies"), ("services", "n_services"),
                       ("applications", "n_apps"), ("hosts", "n_hosts")):
        audit.record("configured_size." + table, abs(counts[table] - config[key]))
    fks = {
        "companies": ("company_id", ["customer_app_history.company_id", "customer_impacts.company_id",
                                    "exposures.company_id", "labels.company_id"]),
        "applications": ("app_id", ["customer_app_history.app_id", "app_service_history.app_id", "services.app_id",
                                  "customer_impacts.app_id", "exposures.app_id"]),
        "services": ("service_id", ["app_service_history.service_id", "service_host_history.service_id",
                   "service_dependencies.source_service_id", "service_dependencies.target_service_id", "changes.service_id",
                   "episodes.service_id", "incidents.root_service_id", "metrics.service_id"]),
        "hosts": ("host_id", ["services.host_id", "service_host_history.host_id"]),
        "incidents": ("incident_id", ["customer_impacts.incident_id", "exposures.incident_id"]),
        "changes": ("change_id", ["change_outcomes.change_id"]),
    }
    for parent, (pkey, children) in fks.items():
        for pair in children:
            child, ckey = pair.split(".")
            audit.fk(child, ckey, parent, pkey)
    audit.fk("hosts", "ci_id", "cmdb_ci", "sys_id")
    audit.fk("ci_entity_map", "ci_id", "cmdb_ci", "sys_id")
    audit.fk("episodes", "incident_id", "incidents", "incident_id", nullable=True)
    audit.sql("ci.valid_entity", """SELECT count(*) FROM ci_entity_map m
        LEFT JOIN hosts h ON h.host_id=m.entity_id LEFT JOIN services s ON s.service_id=m.entity_id
        WHERE NOT coalesce((upper(m.entity_type)='HOST' AND h.host_id IS NOT NULL) OR
                           (upper(m.entity_type)='SERVICE' AND s.service_id IS NOT NULL), false)""")
    audit.sql("hosts.matching_ci", """SELECT count(*) FROM hosts h ANTI JOIN ci_entity_map m
        ON m.ci_id=h.ci_id AND m.entity_id=h.host_id""")
    audit.sql("outcomes.every_change", "SELECT count(*) FROM changes ANTI JOIN change_outcomes USING(change_id)")
    for table, keys in HISTORIES.items():
        audit.bad("intervals.valid." + table, table, """valid_from_ms IS NULL OR available_at_ms IS NULL OR
            valid_to_ms <= valid_from_ms OR ((valid_to_ms IS NULL) <> (valid_to_known_at_ms IS NULL))""")
        audit.sql("intervals.no_overlap." + table, f"""SELECT count(*) FROM (
            SELECT valid_from_ms, max(coalesce(valid_to_ms, 9223372036854775807)) OVER (
                PARTITION BY {keys} ORDER BY valid_from_ms, coalesce(valid_to_ms,9223372036854775807)
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS previous_end FROM {table}
            ) WHERE valid_from_ms < previous_end""")
    audit.bad("customer_mapping.bounds", "customer_app_history", "resilience IS NULL OR NOT isfinite(resilience) OR resilience NOT BETWEEN 0 AND 1 OR usage_weight IS NULL OR NOT isfinite(usage_weight) OR usage_weight <= 0")
    audit.bad("dependencies.no_self", "service_dependencies", "source_service_id=target_service_id")
    audit.sql("applications.have_services", "SELECT count(*) FROM applications ANTI JOIN app_service_history USING(app_id)")
    audit.sql("companies.have_mapping", "SELECT count(*) FROM companies ANTI JOIN customer_app_history USING(company_id)")


def _events(audit, start, end):
    audit.bad("episodes.time_and_family", "episodes", f"""precursor_start_ms IS NULL OR onset_ms IS NULL OR end_ms IS NULL
        OR causes_incident IS NULL OR precursor_start_ms < {start} OR onset_ms < precursor_start_ms
        OR end_ms <= onset_ms OR end_ms > {end} OR causes_incident <> (incident_id IS NOT NULL)
        OR strength IS NULL OR NOT isfinite(strength) OR strength <= 0""")
    audit.bad("incidents.lifecycle", "incidents", f"""onset_ms IS NULL OR end_ms IS NULL OR detected_ms IS NULL OR
        available_at_ms IS NULL OR onset_ms < {start} OR end_ms > {end} OR end_ms <= onset_ms
        OR detected_ms < onset_ms OR available_at_ms < detected_ms""")
    benign, sudden, with_precursor = audit.con.execute("""SELECT count(*) FILTER(WHERE NOT causes_incident),
        count(*) FILTER(WHERE causes_incident AND precursor_start_ms=onset_ms),
        count(*) FILTER(WHERE causes_incident AND precursor_start_ms<onset_ms) FROM episodes""").fetchone()
    audit.details["episode_mix"] = {"benign_episodes": benign, "incident_episodes_without_precursor": sudden,
                                   "incident_episodes_with_precursor": with_precursor}
    family = audit.con.execute("""WITH sizes AS (SELECT i.incident_id,count(distinct x.company_id) n FROM incidents i
        LEFT JOIN customer_impacts x USING(incident_id) GROUP BY i.incident_id)
        SELECT count(*), count(*) FILTER(WHERE n>0), count(*) FILTER(WHERE n>1), max(n), median(n) FROM sizes""").fetchone()
    audit.details["family_structure"] = dict(zip(("incident_families","families_with_observed_impacts",
        "families_with_multiple_impacted_customers","max_impacted_customers","median_impacted_customers"), family))
    audit.sql("incidents.root_episode", """SELECT count(*) FROM incidents i ANTI JOIN episodes e
        ON e.incident_id=i.incident_id AND e.service_id=i.root_service_id AND e.onset_ms=i.onset_ms""")
    audit.bad("changes.lifecycle", "changes", """announced_ms IS NULL OR planned_start_ms IS NULL OR executed_ms IS NULL
        OR available_at_ms IS NULL OR announced_ms > executed_ms OR executed_ms > available_at_ms
        OR rollout_fraction IS NULL OR rollout_fraction NOT BETWEEN 0 AND 1
        OR risk_class IS NULL OR risk_class NOT IN ('low','medium','high')""")
    audit.sql("changes.outcome_delay", """SELECT count(*) FROM changes c JOIN change_outcomes o USING(change_id)
        WHERE o.recorded_ms IS NULL OR o.recorded_ms < c.executed_ms
        OR o.outcome IS NULL OR o.outcome NOT IN ('successful','rolled_back','failed')""")
    audit.sql("impacts.time_within_incident", f"""SELECT count(*) FROM customer_impacts p JOIN incidents i USING(incident_id)
        WHERE p.onset_ms IS NULL OR p.end_ms IS NULL OR p.available_at_ms IS NULL OR p.onset_ms < i.onset_ms
        OR p.end_ms > i.end_ms OR p.onset_ms >= p.end_ms OR p.available_at_ms < p.onset_ms
        OR p.available_at_ms > p.onset_ms + {72 * HOUR}""")
    triple = "incident_id, company_id, app_id"
    for table in ("exposures", "customer_impacts"):
        audit.sql("unique_family_company_app." + table, f"SELECT coalesce(sum(n-1),0) FROM (SELECT count(*) n FROM {table} GROUP BY {triple})")
    audit.sql("exposures.match_impacts", f"""SELECT count(*) FROM exposures e FULL JOIN customer_impacts p USING ({triple})
        WHERE e.exposed_ms IS NULL OR e.was_impacted IS DISTINCT FROM (p.impact_id IS NOT NULL) OR p.onset_ms < e.exposed_ms""")
    audit.sql("exposures.actual_mapping", """SELECT count(*) FROM exposures e ANTI JOIN customer_app_history h ON
        e.company_id=h.company_id AND e.app_id=h.app_id AND h.valid_from_ms <= e.exposed_ms
        AND (h.valid_to_ms IS NULL OR e.exposed_ms < h.valid_to_ms)""")


def _observables(audit, start, end, deep):
    audit.bad("metrics.event_time_and_ranges", "metrics", f"""timestamp_ms IS NULL OR available_at_ms IS NULL OR
        timestamp_ms <= {start} OR timestamp_ms > {end} OR available_at_ms < timestamp_ms OR request_count < 0 OR
        error_rate NOT BETWEEN 0 AND 1 OR cpu_percent NOT BETWEEN 0 AND 100 OR memory_percent NOT BETWEEN 0 AND 100 OR
        latency_p95_ms < 0 OR NOT isfinite(latency_p95_ms) OR NOT isfinite(error_rate) OR NOT isfinite(cpu_percent)
        OR NOT isfinite(memory_percent)""")
    audit.bad("features.known_values", "features", """timestamp_ms IS NULL OR source_max_available_at_ms > timestamp_ms
        OR app_count IS NULL OR app_count < 0 OR recent_change_count_24h IS NULL OR recent_change_count_24h < 0
        OR high_risk_change_count_24h IS NULL OR high_risk_change_count_24h NOT BETWEEN 0 AND recent_change_count_24h
        OR known_planned_change_count_24h IS NULL OR known_planned_change_count_24h < 0
        OR telemetry_coverage IS NULL OR telemetry_coverage NOT BETWEEN 0 AND 1
        OR max_error_rate_6h NOT BETWEEN 0 AND 1 OR max_cpu_percent_6h NOT BETWEEN 0 AND 100
        OR max_memory_percent_6h NOT BETWEEN 0 AND 100 OR max_latency_p95_ms_6h < 0""")
    required = set(FEATURES) | {"row_id", "company_id", "timestamp_ms", "source_max_available_at_ms"}
    actual = {row[0] for row in audit.con.execute("DESCRIBE features").fetchall()}
    mismatch = (required - actual) | (actual - required - {"reachable_service_count"})
    audit.record("features.strict_column_allowlist", len(mismatch))
    audit.details["feature_column_difference"] = sorted(mismatch)
    for table in (*TABLES, "metrics"):
        fields = {row[0].lower() for row in audit.con.execute(f"DESCRIBE {table}").fetchall()}
        blocked = {"target", "eligible", "ongoing_impact", "scenario", "strength", "causes_incident",
                   "incident_id", "episode_id", "onset_ms", "precursor_start_ms", "was_impacted", "outcome"}
        audit.record("public_columns." + table, len(fields & blocked))
    if deep:
        audit.sql("metrics.unique_service_timestamp", """SELECT coalesce(sum(n-1),0) FROM (
            SELECT count(*) n FROM metrics GROUP BY service_id, timestamp_ms HAVING count(*)>1)""")


def _labels(audit, config, start, end):
    horizon = int(config["horizon_hours"]) * HOUR
    first = start + int(config["burn_in_days"]) * DAY
    val = start + config["train_days"] * DAY
    test = val + config["validation_days"] * DAY
    n_anchors = max(0, (end - horizon - first) // DAY + 1)
    audit.record("labels.full_grid", abs(audit.details["rows"]["labels"] - n_anchors * config["n_companies"]))
    audit.bad("labels.valid_anchor", "labels", f"""timestamp_ms IS NULL OR horizon_end_ms IS NULL OR target IS NULL OR
        ongoing_impact IS NULL OR eligible IS NULL OR split IS NULL OR timestamp_ms < {first}
        OR (timestamp_ms-{start}) % {DAY} <> 0 OR horizon_end_ms <> timestamp_ms + {horizon} OR horizon_end_ms > {end}
        OR split NOT IN ('train','validation','test','purged')""")
    audit.bad("labels.chronological_split", "labels", f"""(split='train' AND (timestamp_ms >= {val} OR horizon_end_ms >= {val}))
        OR (split='validation' AND (timestamp_ms < {val} OR timestamp_ms >= {test} OR horizon_end_ms >= {test}))
        OR (split='test' AND timestamp_ms < {test})""")
    audit.sql("labels.unique_company_anchor", """SELECT coalesce(sum(n-1),0) FROM (
        SELECT count(*) n FROM labels GROUP BY company_id, timestamp_ms HAVING count(*)>1)""")
    audit.sql("labels.features_alignment", """SELECT count(*) FROM labels l FULL JOIN features f USING(row_id)
        WHERE l.company_id IS DISTINCT FROM f.company_id OR l.timestamp_ms IS DISTINCT FROM f.timestamp_ms""")
    audit.con.execute("""CREATE TEMP TABLE positive_truth AS
        SELECT l.row_id, first(i.incident_id ORDER BY i.onset_ms,i.incident_id) AS first_id,
               min(i.available_at_ms) AS first_known
        FROM labels l JOIN customer_impacts i ON l.company_id=i.company_id AND i.onset_ms > l.timestamp_ms
             AND i.onset_ms <= l.horizon_end_ms GROUP BY l.row_id""")
    audit.con.execute("""CREATE TEMP TABLE ongoing_truth AS SELECT DISTINCT l.row_id FROM labels l
        JOIN customer_impacts i ON l.company_id=i.company_id AND i.onset_ms <= l.timestamp_ms AND i.end_ms > l.timestamp_ms""")
    audit.sql("labels.recomputed_targets_and_maturity", f"""SELECT count(*) FROM labels l LEFT JOIN positive_truth p USING(row_id)
        WHERE l.target IS DISTINCT FROM (p.row_id IS NOT NULL) OR l.primary_incident_id IS DISTINCT FROM p.first_id
        OR l.label_available_at_ms IS DISTINCT FROM coalesce(p.first_known, l.horizon_end_ms + {72*HOUR})""")
    audit.sql("labels.recomputed_ongoing_and_eligibility", """SELECT count(*) FROM labels l LEFT JOIN ongoing_truth o USING(row_id)
        WHERE l.ongoing_impact IS DISTINCT FROM (o.row_id IS NOT NULL) OR l.eligible IS DISTINCT FROM (o.row_id IS NULL)""")
    # Count every incident overlapping a target window, including positives with multiple families.
    overlaps = audit.con.execute("""WITH families AS (SELECT DISTINCT i.incident_id, l.split FROM labels l
        JOIN customer_impacts i ON i.company_id=l.company_id AND i.onset_ms > l.timestamp_ms AND i.onset_ms <= l.horizon_end_ms
        WHERE l.eligible AND l.split <> 'purged') SELECT count(*) FROM (
        SELECT incident_id FROM families GROUP BY incident_id HAVING count(*)>1)""").fetchone()[0]
    audit.details["incident_families_in_multiple_scored_splits"] = overlaps
    audit.record("labels.incident_families_do_not_cross_scored_splits", overlaps)
    audit.sql("labels.exact_horizon_and_family_purges", f"""WITH disputed AS (SELECT incident_id
        FROM customer_impacts GROUP BY incident_id HAVING (min(onset_ms)<{val} AND max(onset_ms)>={val})
        OR (min(onset_ms)<{test} AND max(onset_ms)>={test})), spanning AS (
        SELECT DISTINCT l.row_id FROM labels l JOIN customer_impacts i ON i.company_id=l.company_id
        AND i.onset_ms>l.timestamp_ms AND i.onset_ms<=l.horizon_end_ms JOIN disputed d USING(incident_id))
        SELECT count(*) FROM labels l LEFT JOIN spanning s USING (row_id) WHERE l.split IS DISTINCT FROM
        CASE WHEN s.row_id IS NOT NULL OR (l.timestamp_ms<{val} AND l.horizon_end_ms>={val}) OR
            (l.timestamp_ms<{test} AND l.horizon_end_ms>={test}) THEN 'purged'
        WHEN l.timestamp_ms<{val} THEN 'train' WHEN l.timestamp_ms<{test} THEN 'validation' ELSE 'test' END""")
    audit.details["split_populations"] = [
        {"split": s, "rows": n, "eligible": e, "eligible_positive": p, "distinct_primary_families": k}
        for s, n, e, p, k in audit.con.execute("""SELECT split, count(*), count(*) FILTER(WHERE eligible),
            count(*) FILTER(WHERE eligible AND target), count(distinct primary_incident_id) FILTER(WHERE eligible)
            FROM labels GROUP BY split ORDER BY split""").fetchall()
    ]


def _active(alias, anchor="p.timestamp_ms"):
    a = alias
    return (f"{a}.available_at_ms <= {anchor} AND {a}.valid_from_ms <= {anchor} "
            f"AND ({a}.valid_to_ms IS NULL OR {anchor} < {a}.valid_to_ms OR {anchor} < {a}.valid_to_known_at_ms)")


def _feature_probes(audit):
    con = audit.con
    # Deliberately include retrospective mapping disagreements where at least one exists at a daily anchor.
    con.execute("""CREATE TEMP TABLE probes AS
        WITH random_rows AS (SELECT row_id FROM features ORDER BY hash(row_id, 99419), row_id LIMIT 180),
        changed AS (SELECT f.row_id FROM customer_app_history h JOIN features f ON h.company_id=f.company_id
        AND ((h.valid_from_ms <= f.timestamp_ms AND f.timestamp_ms < h.available_at_ms)
         OR (h.valid_to_ms <= f.timestamp_ms AND f.timestamp_ms < h.valid_to_known_at_ms))
        ORDER BY hash(f.row_id, 613), f.row_id LIMIT 60)
        SELECT f.* FROM features f SEMI JOIN (SELECT * FROM random_rows UNION SELECT * FROM changed) v USING(row_id)""")
    con.execute(f"""CREATE TEMP TABLE active_apps AS SELECT DISTINCT p.row_id,p.timestamp_ms,h.app_id FROM probes p
        JOIN customer_app_history h ON h.company_id=p.company_id AND {_active("h")}""")
    con.execute(f"""CREATE TEMP TABLE direct_services AS SELECT DISTINCT p.row_id,p.timestamp_ms,h.service_id FROM active_apps p
        JOIN app_service_history h ON h.app_id=p.app_id AND {_active("h")}""")
    con.execute(f"""CREATE TEMP TABLE reachable AS SELECT * FROM direct_services UNION
        SELECT p.row_id,p.timestamp_ms,d.target_service_id FROM direct_services p JOIN service_dependencies d
        ON p.service_id=d.source_service_id AND {_active("d")}""")
    con.execute(f"""CREATE TEMP TABLE metric_probe AS SELECT p.row_id, count(distinct m.service_id) AS observed,
        max(m.error_rate) AS max_error_rate_6h, max(m.cpu_percent) AS max_cpu_percent_6h,
        max(m.latency_p95_ms) AS max_latency_p95_ms_6h, max(m.memory_percent) AS max_memory_percent_6h,
        max(m.available_at_ms) AS used_metric_at FROM reachable p JOIN metrics m ON p.service_id=m.service_id
        AND m.timestamp_ms > p.timestamp_ms - {6*HOUR} AND m.timestamp_ms <= p.timestamp_ms
        AND m.available_at_ms <= p.timestamp_ms GROUP BY p.row_id""")
    con.execute(f"""CREATE TEMP TABLE change_probe AS SELECT p.row_id,
        count(*) FILTER(WHERE c.executed_ms > p.timestamp_ms-{DAY} AND c.executed_ms <= p.timestamp_ms
            AND c.available_at_ms <= p.timestamp_ms) AS recent_change_count_24h,
        count(*) FILTER(WHERE c.executed_ms > p.timestamp_ms-{DAY} AND c.executed_ms <= p.timestamp_ms
            AND c.available_at_ms <= p.timestamp_ms AND c.risk_class='high') AS high_risk_change_count_24h,
        count(*) FILTER(WHERE c.planned_start_ms > p.timestamp_ms AND c.planned_start_ms <= p.timestamp_ms+{DAY}
            AND c.announced_ms <= p.timestamp_ms) AS known_planned_change_count_24h
        FROM reachable p JOIN changes c USING (service_id) GROUP BY p.row_id""")
    con.execute("""CREATE TEMP TABLE probe_truth AS SELECT p.row_id, coalesce(a.n,0) AS app_count,
        coalesce(r.n,0) AS reachable_service_count, coalesce(m.observed / r.n, 0) AS telemetry_coverage, m.* EXCLUDE(row_id,observed),
        coalesce(c.recent_change_count_24h,0) AS recent_change_count_24h,
        coalesce(c.high_risk_change_count_24h,0) AS high_risk_change_count_24h,
        coalesce(c.known_planned_change_count_24h,0) AS known_planned_change_count_24h
        FROM probes p LEFT JOIN (SELECT row_id, count(*) n FROM active_apps GROUP BY row_id) a USING(row_id)
        LEFT JOIN (SELECT row_id,count(*) n FROM reachable GROUP BY row_id) r USING(row_id)
        LEFT JOIN metric_probe m USING(row_id) LEFT JOIN change_probe c USING(row_id)""")
    feature_cols = set(FEATURES)
    if "reachable_service_count" in {r[0] for r in con.execute("DESCRIBE features").fetchall()}:
        feature_cols.add("reachable_service_count")
    for col in sorted(feature_cols):
        audit.sql("recomputed_feature." + col, f"""SELECT count(*) FROM probes p JOIN probe_truth t USING(row_id)
            WHERE (p.{col} IS NULL) <> (t.{col} IS NULL) OR abs(p.{col}-t.{col}) > 1e-5 * greatest(1,abs(t.{col}))""")
    audit.sql("features.source_max_covers_telemetry", """SELECT count(*) FROM probes p JOIN probe_truth t USING(row_id)
        WHERE t.used_metric_at IS NOT NULL AND (p.source_max_available_at_ms IS NULL OR t.used_metric_at > p.source_max_available_at_ms)""")
    audit.details["feature_recomputation_rows"] = con.execute("SELECT count(*) FROM probes").fetchone()[0]


def _spread(paths, k=3):
    return [paths[i] for i in sorted({round(j*(len(paths)-1)/(k-1)) for j in range(k)})] if paths else []


def _raw(audit, root, config):
    raw = root / "raw"
    con = audit.con
    metric_files = sorted((raw / "dynatrace/metrics").glob("day=*/query.jsonl.gz"))
    audit.record("raw.metric_daily_files", abs(len(metric_files) - config["days"]))
    probes = []
    format_errors = 0
    for path in _spread(metric_files):
        with gzip.open(path, "rt") as stream:
            response = json.loads(next(stream))
        kinds = set()
        for result in response["result"]:
            col = result["metricId"].removeprefix("custom:synthetic.service.")
            kinds.add(col)
            if col not in METRICS:
                continue
            for series in _spread(result["data"]):
                service = series["dimensionMap"]["dt.entity.service"]
                times, values = series["timestamps"], series["values"]
                if len(times) != len(values) or times != sorted(set(times)):
                    format_errors += 1
                    continue
                for pos in _spread(list(range(len(times)))):
                    probes.append((service, times[pos], col, values[pos]))
        format_errors += len(set(METRICS) ^ kinds)
    audit.record("raw.metric_arrays", format_errors)
    if probes:
        df = pd.DataFrame(probes, columns=["service_id", "timestamp_ms", "metric", "val"])
        con.register("json_metric_points", df)
        value_case = "CASE p.metric " + " ".join(f"WHEN '{k}' THEN m.{k}" for k in METRICS) + " END"
        audit.sql("raw.normalized_metric_values", f"""SELECT count(*) FROM json_metric_points p
            LEFT JOIN metrics m USING(service_id,timestamp_ms) WHERE m.telemetry_id IS NULL
            OR (({value_case}) IS NULL) <> (p.val IS NULL)
            OR abs(({value_case}) - p.val) > greatest(1,abs(p.val))*1e-6""")
    audit.record("raw.has_sampled_metric_points", int(not probes))
    audit.details["sampled_raw_metric_values"] = len(probes)

    splunk = raw / "splunk"
    base_rows, audit_rows = [], []
    manifest_rows = 0
    for path in splunk.glob("*/bucket_*/manifest.json"):
        rec = json.loads(path.read_text())
        manifest_rows += rec["records"]
    hec_bad = 0
    for index_dir in sorted(splunk.iterdir()):
        if not index_dir.is_dir():
            continue
        for path in _spread(sorted(index_dir.glob("bucket_*/events.jsonl.gz"))):
            with gzip.open(path, "rt") as stream:
                for lineno, line in enumerate(stream):
                    if lineno >= 6:
                        break
                    event = json.loads(line)
                    attrs = event["fields"]
                    t = round(float(event["time"]) * 1000)
                    available = int(attrs["synthetic_available_at_ms"])
                    required = {"time", "host", "source", "sourcetype", "index", "event", "fields"}
                    if required - event.keys() or event["index"] != index_dir.name or available < t or not attrs.get("synthetic_event_id"):
                        hec_bad += 1
                    if attrs.get("telemetry_id") is not None:
                        base_rows.append((attrs["telemetry_id"], attrs["service_id"], t, available))
                    elif attrs.get("change_id") is not None:
                        audit_rows.append(attrs["change_id"])
                    else:
                        hec_bad += 1
    audit.record("raw.hec_shape_time", hec_bad)
    if base_rows:
        df = pd.DataFrame(base_rows, columns=["telemetry_id", "service_id", "t", "available"])
        con.register("base_log_samples", df)
        step = int(config["step_minutes"]) * 60_000
        audit.sql("raw.hec_source_observation", f"""SELECT count(*) FROM base_log_samples b LEFT JOIN metrics m USING(telemetry_id)
            WHERE m.service_id IS DISTINCT FROM b.service_id OR b.t < m.timestamp_ms-{step} OR b.t >= m.timestamp_ms
            OR b.available < m.available_at_ms""")
    audit.record("raw.hec_base_sample_present", int(config["logs_per_day"] > 0 and not base_rows))
    if audit_rows:
        con.register("audit_log_samples", pd.DataFrame({"change_id": audit_rows}))
        audit.sql("raw.hec_change_exists", "SELECT count(*) FROM audit_log_samples ANTI JOIN changes USING(change_id)")
    source = json.loads((raw / "source_manifest.json").read_text())
    audit.record("raw.configured_base_log_events", abs(source["base_log_events"] - config["days"] * config["logs_per_day"]))
    audit.record("raw.hec_bucket_manifest_total", abs(manifest_rows - source["hec_events"]))
    audit.details["hec_samples"] = {"base": len(base_rows), "audit": len(audit_rows), "bucket_manifest_records": manifest_rows}

    for kind, table, key in (("APPLICATION","applications","app_id"), ("SERVICE","services","service_id"), ("HOST","hosts","host_id")):
        canonical = {row[0] for row in con.execute(f"SELECT {key} FROM {table}").fetchall()}
        seen, errors = set(), 0
        pages = sorted((raw / "dynatrace/entities").glob(f"{kind}-*.json"))
        for index, path in enumerate(pages):
            page = json.loads(path.read_text())
            expected_page = pages[index + 1].stem if index + 1 < len(pages) else None
            errors += int(page["totalCount"] != len(canonical) or page["nextPageKey"] != expected_page)
            for entity in page["entities"]:
                tags = {t["key"]:t.get("value") for t in entity["tags"]}
                entity_key = tags.get(key)
                errors += int(entity["type"] != kind or entity_key in seen or
                              (kind != "APPLICATION" and entity["entityId"] != entity_key))
                seen.add(entity_key)
        audit.record("raw.entities." + kind, errors + len(seen ^ canonical))
    problem_dir = raw / "dynatrace/problems"
    provenance = {(x["problem_id"], x["status"]):x["available_at_ms"]
                  for x in json.loads((problem_dir / "availability.json").read_text())}
    problems = []
    with gzip.open(problem_dir / "lifecycle.jsonl.gz", "rt") as stream:
        for line in stream:
            for p in json.loads(line)["problems"]:
                key = (p["problemId"], p["status"])
                problems.append((*key, p["startTime"], p["endTime"], provenance.get(key)))
    if len(problems) != len(provenance):
        audit.record("raw.problem_sidecar_keys", 1)
    con.register("problem_states", pd.DataFrame(problems, columns=["incident_id", "state", "t0", "t1", "known"]))
    stop = config["start_ms"] + config["days"] * DAY
    audit.sql("raw.problem_observable_lifecycle", f"""WITH clocks AS (
        SELECT incident_id, detected_ms, end_ms, greatest(available_at_ms,detected_ms) opened FROM incidents),
        expected AS (SELECT incident_id,'OPEN' AS state, detected_ms AS t0,-1 AS t1, opened AS known FROM clocks
          WHERE opened < {stop} UNION ALL SELECT incident_id,'CLOSED',detected_ms,end_ms,greatest(opened+1,end_ms)
          FROM clocks WHERE greatest(opened+1,end_ms) < {stop})
        SELECT (SELECT count(*) FROM (SELECT * FROM expected EXCEPT ALL SELECT * FROM problem_states))
             + (SELECT count(*) FROM (SELECT * FROM problem_states EXCEPT ALL SELECT * FROM expected))""")
    audit.details["observable_davis_state_records"] = len(problems)


def _fingerprint(audit, config):
    # A lightweight replay signal. Full-file archive manifests account for every byte.
    digest = hashlib.sha256()
    digest.update(json.dumps(config, sort_keys=True, separators=(",", ":")).encode())
    for name in ("companies", "customer_app_history", "episodes", "customer_impacts", "labels", "features"):
        col = {"episodes":"episode_id", "customer_impacts":"impact_id", "labels":"row_id",
               "features":"row_id", "companies":"company_id", "customer_app_history":"mapping_id"}[name]
        rows = audit.con.execute(f"SELECT * FROM {name} ORDER BY hash({col}, 716), {col} LIMIT 20").fetchall()
        digest.update(name.encode())
        digest.update(json.dumps(rows, separators=(",", ":"), default=str).encode())
    audit.details["logical_probe_sha256"] = digest.hexdigest()


def validate_dataset(output_dir: Path, config: dict, deep: bool = True) -> dict:
    root = Path(output_dir)
    dest = root / "reports" / "validation.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    primary = {**TABLES, **TRUTH, "customer_impacts": "impact_id", "metrics": "telemetry_id", "features": "row_id", "labels": "row_id"}
    paths = {k: root / f"data/tables/{k}.parquet" for k in TABLES}
    paths.update({k: root / f"data/ground_truth/{k}.parquet" for k in TRUTH})
    paths.update(customer_impacts=root/"data/outcomes/customer_impacts.parquet", metrics=root/"data/telemetry/day=*/metrics.parquet",
                 features=root/"data/features/customer_day.parquet", labels=root/"data/labels/customer_day.parquet")
    start = int(config["start_ms"])
    end = start + config["days"] * DAY
    con = duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='1GB'")
    audit = _Audit(con)
    error = None
    try:
        _tables(audit, paths, primary, config)
        _events(audit, start, end)
        truth_links = root / "data/ground_truth/change_episode_links.parquet"
        if truth_links.exists():
            con.execute(f"CREATE VIEW change_links AS SELECT * FROM read_parquet({_quote(truth_links)})")
            audit.fk("change_links", "change_id", "changes", "change_id")
            audit.fk("change_links", "episode_id", "episodes", "episode_id")
            audit.sql("linked_change.episode_time_and_service", """SELECT count(*) FROM change_links l
                JOIN changes c USING(change_id) JOIN episodes e USING(episode_id)
                WHERE c.service_id IS DISTINCT FROM e.service_id OR c.executed_ms > e.precursor_start_ms""")
        _observables(audit, start, end, deep)
        _labels(audit, config, start, end)
        if deep:
            _feature_probes(audit)
            _raw(audit, root, config)
        _fingerprint(audit, config)
    except Exception as exc:
        error = exc
    finally:
        con.close()
    failures = {name: n for name, n in audit.checks.items() if n}
    report = {"passed": error is None and not failures, "deep": deep, "seed": config["seed"],
              "schema_version": config["schema_version"], "failed_checks": failures,
              "check_violations": audit.checks, **audit.details}
    if error is not None:
        report["error"] = f"{type(error).__name__}: {error}"
    temp = dest.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    temp.replace(dest)
    if error:
        raise RuntimeError(f"Dataset validation could not finish: {error}") from error
    if failures:
        raise ValueError(f"Dataset validation failed: {failures}")
    return report
