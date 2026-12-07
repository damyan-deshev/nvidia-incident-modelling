# Full dataset dictionary

The full preset follows 30,000 fictional companies from **2026-08-01 00:00 UTC through 2026-10-30 00:00 UTC**. The first seven days provide feature history. Each company has 83 daily prediction anchors from August 8 through October 29. Anchor and horizon endpoints use different inclusion rules, given below.

Row counts come from the full dataset's Parquet footers. Field names refer to those files. In the DuckDB catalog, `data/tables/` appears as `observed`, the daily telemetry partitions appear as one `telemetry.metrics` view, and each other data directory has its own schema. PK and FK identify logical primary and foreign keys. All identifiers and categorical fields are UTF-8 strings. Normalized clocks ending in `_ms` use signed 64-bit Unix milliseconds UTC. The latency measure `latency_p95_ms` is a duration in milliseconds.

## Public entity and change tables

Each file lives at `data/tables/<name>.parquet`. Entity catalogs describe synthetic identities created before the observation period. Use the relationship histories for assignments at a historical cutoff.

| Table | Rows | Keys and clock | Remaining fields and meaning |
| --- | ---: | --- | --- |
| `companies` | 30,000 | PK `company_id`. External account key `sf_account_id`. `created_ms` marks creation. | `company_name`, `website` (reserved test domain), `industry`, `region`, `tier` (standard, premium, enterprise), `annual_revenue_usd` (int64 whole USD), `employee_count` (int32 people). |
| `applications` | 3,000 | PK `app_id`. `created_ms` marks creation. | `app_name`, `app_type` (API, web, batch, analytics, identity), `business_criticality` (tier1–tier3), `owning_team`. |
| `services` | 6,000 | PK `service_id`. FK `app_id` → applications, `host_id` → hosts. `created_ms` marks creation. | `service_name`, `technology`, initial host `region`, `tier` (frontend or backend). The host FK records the initial placement. Obtain the current host and its region through `service_host_history`. |
| `hosts` | 3,000 | PK `host_id`. FK `ci_id` → `cmdb_ci.sys_id`. `created_ms` marks creation. | `hostname`, `region`, `cloud` (aws, azure, private), `cpu_cores` (int64 logical count), `memory_gib` (int64 GiB). |
| `cmdb_ci` | 3,000 | PK `sys_id`. FK `host_id` → hosts. `created_ms` marks creation. | `name` (hostname), `region`, `cloud`, `cpu_cores`, `memory_gib`, `sys_class_name` (cmdb_ci_server), `install_status` (int64 code 1 throughout this export). |
| `changes` | 30,873 | PK `change_id`. FK `service_id` → services. `announced_ms` publishes `planned_start_ms`. `executed_ms` marks execution and `available_at_ms` publishes its record. | `change_type` (deployment, configuration, schema_migration, infrastructure), `risk_class` (low, medium, high), `rollout_fraction` (float32 share of rollout), `team`. Filter execution fields by execution-record availability. |

## Public relationship histories

All five histories carry four clocks. `valid_from_ms` starts the effective interval. Nullable `valid_to_ms` ends it exclusively. `available_at_ms` publishes the opening record. Nullable `valid_to_known_at_ms` publishes its closure. Only effective and published relationships contribute at prediction time. The SQL predicate for an anchor `T` is

```sql
available_at_ms <= T AND valid_from_ms <= T
AND (valid_to_ms IS NULL OR T < valid_to_ms OR T < valid_to_known_at_ms)
```

A delayed closure can keep the earlier assignment visible until the update arrives. Simulation of actual exposure uses `valid_from_ms <= t AND (valid_to_ms IS NULL OR t < valid_to_ms)`. The customer-context SQL in `queries/` demonstrates the as-known rule across application, service, and host mappings.

| Table | Rows | Key and relationship | Other fields |
| --- | ---: | --- | --- |
| `customer_app_history` | 89,880 | PK `mapping_id`. FK `company_id` → companies, `app_id` → applications. | `usage_weight` (positive, dimensionless relative usage) and `resilience` (0–1) are float64. |
| `app_service_history` | 6,000 | PK `mapping_id`. FK `app_id` → applications, `service_id` → services. | Stable application ownership in this release. |
| `service_host_history` | 6,589 | PK `mapping_id`. FK `service_id` → services, `host_id` → hosts. | Includes service moves during the run. |
| `service_dependencies` | 5,337 | PK `dependency_id`. Both `source_service_id` and `target_service_id` reference services. | Direction is caller → upstream dependency. Disturbances can propagate back to callers. |
| `ci_entity_map` | 9,589 | PK `mapping_id`. FK `ci_id` → `cmdb_ci.sys_id`. | `entity_type` selects HOST or SERVICE for the typed `entity_id` FK. A host CI can represent the host and multiple services resident on it. |

## Observed service telemetry

`data/telemetry/day=YYYY-MM-DD/metrics.parquet` contains 12,933,943 service-hour rows across 90 partitions. Each partition includes the midnight endpoint of its last interval. Of 12,960,000 possible service-hours, 26,057 are absent. The files retain 64,669,715 metric positions, including 207,013 null values. A missing row, a missing value and a measured zero are distinct observations.

| Field | Physical type | Definition |
| --- | --- | --- |
| `telemetry_id`, `service_id` | string | Row PK and service FK. The service and interval end also identify a unique row. |
| `timestamp_ms`, `available_at_ms` | int64 | Completed hourly interval end and time the measurement became available. |
| `request_count` | int32 | Requests in the completed interval. All retained rows have a count. |
| `error_rate` | float32 | Error fraction, 0–1. 51,405 nulls. |
| `latency_p95_ms` | float32 | 95th-percentile latency in milliseconds. 51,842 nulls. |
| `cpu_percent` | float32 | CPU utilization, 0–100 percent. 52,102 nulls. |
| `memory_percent` | float32 | Memory utilization, 0–100 percent. 51,664 nulls. |

## Customer-day features

`data/features/customer_day.parquet` has 2,490,000 rows. At anchor `T`, the builder follows the company's as-known applications to their services and one upstream service-dependency hop. It counts each reachable service once. Feature construction consumes normalized telemetry, topology, and change records.

| Fields | Type | Definition |
| --- | --- | --- |
| `row_id`, `company_id` | string | Customer-day PK and company FK. The matching label uses the same PK. |
| `timestamp_ms` | int64 | UTC midnight prediction anchor, unique together with `company_id`. |
| `source_max_available_at_ms` | int64 | Latest publication time among included active-route records, telemetry, execution records and plan announcements. The builder checks it is at or before the anchor. |
| `max_error_rate_6h`, `max_latency_p95_ms_6h`, `max_cpu_percent_6h`, `max_memory_percent_6h` | float32 | Maximum observed value across reachable services with measurement end in `(T−6h, T]` and availability at or before T. Units match telemetry. A maximum without observed values is null. |
| `recent_change_count_24h`, `high_risk_change_count_24h` | int32 | Visible executions on reachable services in `(T−24h, T]`, and the subset with high risk. |
| `known_planned_change_count_24h` | int32 | Reachable-service changes announced by T whose planned start falls in `(T, T+24h]`. |
| `app_count`, `reachable_service_count` | int16 | Distinct visible applications and distinct reachable services. |
| `telemetry_coverage` | float32 | Fraction of reachable services with any visible telemetry row in the six-hour window. Zero for an empty reachable set. |

## Outcomes and customer-day labels

`data/outcomes/customer_impacts.parquet` contains 29,075 observed attributions. Its string PK is `impact_id`. The string FKs `incident_id`, `company_id`, and `app_id` link to the family, company, and application. The triple is unique. The interval `[onset_ms, end_ms)` describes the observed impact. `available_at_ms` records when attribution arrived, up to 72 hours after onset. `severity` is minor, major or critical. These retrospective observations supply targets.

`data/labels/customer_day.parquet` has 2,490,000 rows. Join it to features using `row_id`. A company can receive several attributed impacts from one family or from distinct families within a day.

| Fields | Type | Definition |
| --- | --- | --- |
| `row_id`, `company_id`, `timestamp_ms` | string, string, int64 | Customer-day PK, company FK and prediction anchor T. |
| `horizon_end_ms` | int64 | T + 24 hours. Every included horizon ends by the end of observation. |
| `target` | bool | True if any new observed impact starts in `(T, horizon_end_ms]`. |
| `ongoing_impact`, `eligible` | bool | Ongoing means an observed interval contains T. Eligible is its inverse. Ongoing customers may still acquire a new target. |
| `split` | string | train, validation, test, or purged. Validation begins September 24 and test begins October 12. Horizon and family purges apply at both boundaries. |
| `label_available_at_ms` | int64 | Earliest qualifying attribution availability for positives. For negatives, the stored maturity timestamp is horizon end + 72 hours. |
| `primary_incident_id` | string, nullable | FK → incidents. Earliest qualifying onset, with incident ID breaking ties. Null on negatives. |

The full file has 1,380,000 train rows, 509,998 validation rows, 540,000 test rows and 60,002 purged rows. The benchmark further restricts training and calibration according to label maturity. Later observation of a positive customer is evidence of recorded impact. A negative may include an unreported disturbance.

## Hidden simulator tables

These files live under `data/ground_truth/`. They support retrospective diagnosis and validation. Training code should restrict predictive inputs to the public observations available at the anchor.

| Table | Rows | Keys, clocks and fields |
| --- | ---: | --- |
| `incidents` | 2,321 | PK `incident_id`. FK `root_service_id` → services. `onset_ms`, `end_ms` bound the family. `detected_ms` marks detection, `available_at_ms` its publication. `severity`, symptom `title`, and causal `scenario` describe the family. Root scenarios comprise 920 change regressions, 611 capacity incidents, 399 upstream dependency incidents and 391 sudden failures. |
| `episodes` | 9,150 | PK `episode_id`. FK `service_id` → services and nullable `incident_id` → incidents. `precursor_start_ms`, `onset_ms`, `end_ms` define each stress interval. `scenario`, `strength` (float32 amplitude), `causes_incident` (bool family membership). Root and propagated episodes can share an incident. The 3,281 benign spikes have no incident ID. |
| `exposures` | 139,860 | Composite key (`incident_id`, `company_id`, `app_id`) consists of FKs. `exposed_ms` marks the first affected service reaching the app while the customer route is active. `was_impacted` (bool) indicates a matching observed attribution. |
| `change_outcomes` | 30,873 | PK/FK `change_id` → changes. `outcome` (successful, rolled_back, failed), `recorded_ms` (time the outcome was recorded). |
| `change_episode_links` | 2,075 | FK `change_id` → changes, `episode_id` → episodes. Each linked change and root episode occurs once. The pair identifies a release-induced regression or benign stress response. |

## Raw exports

| Path under `raw/` | Contents and time semantics |
| --- | --- |
| `crm/accounts.csv.gz`, `cmdb/cmdb_ci.csv.gz` | CSV snapshots of 30,000 Salesforce-shaped accounts and 3,000 ServiceNow-shaped configuration items. CRM `Id` joins to `sf_account_id`, and CMDB `sys_id` joins to `hosts.ci_id`. |
| `internal_mapping/v1/`, `internal_mapping/v2/` | As-known customer–app and app–CI CSV snapshots dated August 1 and September 15. Each directory's `schema.json` identifies the files, renamed fields, and cutoff. |
| `dynatrace/entities/` | 31 JSON pages covering 12,000 application, service, and host entities in the end-of-run snapshot. Historical replay uses the normalized mapping histories. |
| `dynatrace/metrics/day=YYYY-MM-DD/` | `query.jsonl.gz` holds disjoint service batches, aligned value/timestamp arrays, and explicit missing-value slots. Join points to normalized telemetry on service and interval end to obtain arrival time. Each partition has `provenance.json`. |
| `dynatrace/problems/` | `lifecycle.jsonl.gz` holds 4,638 open or closed problem states. `availability.json` supplies state visibility by problem ID and status. Open records carry `endTime=-1`. |
| `splunk/<index>/bucket_YYYY-MM-DD/` | 360 logical HEC buckets. Each has `events.jsonl.gz` and `manifest.json`. Across application, edge, infrastructure, and change_audit, the files contain 3,600,000 sampled base events and 30,873 change audit events. HEC `time` uses epoch seconds and `fields.synthetic_available_at_ms` uses epoch milliseconds. |

The raw inventory is in `raw/source_manifest.json`. For record shapes, sidecars and replay examples, see `docs/source_formats.md`. For the simulation and label-generation rules, see `docs/events_design.md`.
