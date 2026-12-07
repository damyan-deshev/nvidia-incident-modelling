# Synthetic incident lab — integration contract v1

This is wholly fictitious, reproducible simulation data. It does not establish real-world predictive accuracy. Root owns orchestration, topology, telemetry, packaging, README and Kumo integration. Each worker edits only its assigned files.

## Runtime and layout

Python 3.11+; numpy, pandas, pyarrow, duckdb, scipy, scikit-learn. Root is installing pyarrow/duckdb into `.deps` for this environment; normal users install `requirements.txt`. Package path `src/incident_synth`.

All timestamps within normalized frames are **int64 Unix milliseconds UTC**, with `_ms` suffix. Endpoints are exclusive unless explicitly stated. Nullable end timestamps are allowed. All persisted entity IDs are strings, never Python hashes. Each random subsystem receives an independent stable seed.

Output layout:

```
data/tables/<table>.parquet
data/telemetry/day=YYYY-MM-DD/metrics.parquet
data/labels/customer_day.parquet
data/features/customer_day.parquet
data/ground_truth/<table>.parquet
raw/dynatrace/entities/*.json
raw/dynatrace/metrics/day=YYYY-MM-DD/*.jsonl.gz
raw/dynatrace/problems/*.jsonl.gz
raw/splunk/<index>/bucket_<date>/events.jsonl.gz
reports/*.json
```

Public feature inputs MUST NOT contain hidden driver parameters, future outcomes, episode cause category, true future failure time, or retrospectively joined client impact. Outcome tables and hidden simulation truth are explicitly separate from the feature graph.

## Config dictionary

`seed` int; `start_ms` int; `days` int; `n_companies` int; `n_apps` int; `n_services` int; `n_hosts` int; `step_minutes` int (60 full); `logs_per_day` int; `train_days` int; `validation_days` int; `horizon_hours` int=24; `burn_in_days` int=7; `schema_version` str. `end_ms = start_ms + days*86400000`.

Full: 30,000 companies, 3,000 apps, 6,000 services, 3,000 hosts, 90 days, hourly telemetry, 40,000 log records/day. This means 12,960,000 wide telemetry rows / 64,800,000 metric values, 3.6M Splunk events before added audit events, about 2.5M daily customer prediction anchors. Smoke scales proportionally: 600 companies,60 apps,120 services,60 hosts,14 days,1,000 logs/day,burn-in2,train8,val3.

## Topology frames (root builds)

`companies`: company_id PK (`CO-000001`), sf_account_id, company_name, industry, region, tier, annual_revenue_usd, employee_count, created_ms. All fabricated names/domains.

`applications`: app_id PK (`APP-00001`), app_name, app_type, business_criticality, owning_team, created_ms.

`services`: service_id PK (`SERVICE-<16 hex>`), app_id FK, host_id FK (INITIAL assignment only; history authoritative), service_name, technology, region, tier (`frontend` or `backend`), created_ms. Each app has at least one service. Root may include hidden numeric arrays in a separate dict, not in public tables.

`hosts`: host_id PK (`HOST-<16 hex>`), ci_id FK (`32 hex`), hostname (*.example.test), region, cloud, cpu_cores, memory_gib, created_ms.

`customer_app_history`: mapping_id PK, company_id FK, app_id FK, valid_from_ms, valid_to_ms nullable, available_at_ms, usage_weight float, resilience float [0,1]. Intervals as-of correct; each company has >=1 app. Late arrival does NOT retroactively make a mapping visible.

`app_service_history`: mapping_id PK, app_id FK, service_id FK, valid_from_ms, valid_to_ms nullable, available_at_ms. Initial service ownership is stable; can use static initial mappings in generation.

`service_host_history`: mapping_id PK, service_id FK, host_id FK, valid_from_ms, valid_to_ms nullable, available_at_ms. Some host moves; initial `services.host_id` is not present-time truth.

`service_dependencies`: dependency_id PK, source_service_id FK (caller), target_service_id FK (upstream dependency), valid_from_ms, valid_to_ms nullable, available_at_ms. Only a modest sparse fanout; root creates shared backend dependencies.

`ci_entity_map`: mapping_id PK, ci_id, entity_id (HOST or SERVICE), entity_type, valid_from_ms, valid_to_ms nullable, available_at_ms.

**Bitemporal closure:** every interval-history table additionally includes nullable `valid_to_known_at_ms`. For as-known-active at anchor T, require available_at_ms <= T, valid_from_ms <= T, and (valid_to_ms IS NULL OR T < valid_to_ms OR T < valid_to_known_at_ms). Thus a delayed retirement does not disappear before its retirement is known. Truth/exposure simulation uses actual [valid_from_ms,valid_to_ms) intervals regardless of knowledge delay. Closure publication is carried by valid_to_known_at_ms and enforced in the active-history predicate. The summary feature-provenance clock below is not a separate audit of retired rows.

## Event worker API — events.py

`generate_events(config: dict, topology: dict[str, pandas.DataFrame]) -> dict[str,pandas.DataFrame]`.

Returns these exact required keys (extra truth tables allowed):

1. `changes`: change_id PK, service_id FK, planned_start_ms, announced_ms, executed_ms, available_at_ms (=time the execution record becomes visible), change_type, risk_class (`low`,`medium`,`high`), rollout_fraction float, team. **Do not include final outcome.** Future scheduled changes are only visible via announced_ms.
2. `change_outcomes`: change_id FK, outcome (`successful`,`rolled_back`,`failed`), recorded_ms. Root persists in ground_truth/outcomes (not features).
3. `episodes`: HIDDEN ground truth driving telemetry, one row per service-level stress/incident episode. episode_id PK, incident_id nullable, service_id, scenario (`change_regression`,`capacity`,`dependency`,`sudden`,`benign_spike` etc), precursor_start_ms, onset_ms, end_ms, strength float, causes_incident bool. Onset can be future relative to precursor; true driver fields MUST stay under ground_truth.
4. `incidents`: incident_id PK shared across related services; root_service_id, onset_ms, end_ms, detected_ms, available_at_ms, severity, title, scenario (truth classification). Root will put authoritative incidents under ground_truth; format worker produces lifecycle-aware Davis payloads without future endTime in OPEN records.
5. `customer_impacts`: impact_id PK, incident_id FK, company_id FK, app_id FK, onset_ms, end_ms, available_at_ms, severity. These are **observed** impacts, subset of topology exposures. Do not equate every mapped client with impact. Full offline label table, never automatic feature input.
6. `exposures`: HIDDEN incident_id, company_id, app_id, exposed_ms, was_impacted bool.

Please make incident count scale with services/days; full dataset should have hundreds to a few thousand independent incident families. Include precursor-without-incident false alarms, failures with no precursor, a modest regime change, clustered shared impacts, late attribution. Do not let a deterministic single feature or change risk label perfectly determine outcomes.

Root will join service episodes into telemetry arrays. `strength` is an amplitude multiplier; precursor ramp should precede onset by variable 2–18h, active incident greater magnitude, benign spikes sometimes overlap true ranges. Choose consistent distributions and document. Ensure episodes wholly within observation period or explicitly truncated; labels censor last 24h.

## Telemetry (root)

Each `metrics.parquet` row: telemetry_id PK, service_id FK, timestamp_ms (observation END, so completed hourly measurements), available_at_ms, request_count int, error_rate float [0,1], latency_p95_ms float, cpu_percent float [0,100], memory_percent float [0,100]. May include missing metric values, stream gaps and delayed ingest. No hidden event flag/scenario/target fields. Graph feature time is availability; event time retained separately.

## Format worker API — formats.py

`write_source_formats(output_dir: pathlib.Path, config: dict) -> dict`.

Reads persisted normalized tables + telemetry + ground truth incident lifecycle needed for mock Davis; writes only `raw/` and `docs/source_formats.md` (docs in project root). Return summary counts/files. Streaming/bounded memory. Full telemetry raw Dynatrace metrics can be **daily v2 query response payloads with aligned timestamp/value arrays** (each of 5 metrics per service; no one-object-per-sample requirement). Keep all telemetry values represented or document exact omissions due to nulls; timestamps Unix ms. Include entity IDs, `dimensionMap`/`dimensions` and `dimensionKeys` as applicable. Avoid custom fields inside vendor responses; put ingestion/availability provenance in an adjacent sidecar or explicit documented wrapper.

Splunk: configurable exactly config logs_per_day base events/day, multiple sourcetypes/indexes; selected observed telemetry rows drive severity/logcontent, with normal noise. Build logs deterministically with a separate seed. HEC fields `time` seconds, `host`, `source`, `sourcetype`, `index`, `event`; ingestion time can be `fields.synthetic_available_at_ms` explicitly documented. No retrospective true scenario, label, future onset, or final change outcome before availability. Logical buckets are ordinary gzip HEC import files, NOT native Splunk storage buckets. Root will expose source inventory and loaders. If useful emit normalized log_features/table too via new separate path `data/logs/`, do not overwrite telemetry/topology.

## Label/feature output (root)

`data/labels/customer_day.parquet`: row_id PK, company_id, timestamp_ms anchor, horizon_end_ms, target bool, ongoing_impact bool, eligible bool, split (`train`,`validation`,`test`,`purged`), label_available_at_ms (nullable for zeros until mature), primary_incident_id nullable. A positive means NEW observed impact onset in (anchor,anchor+24h]; exclude ongoing impact from scoring population. Scope label completeness/reporting lag explicitly. Splits chronological with a horizon purge.

`data/features/customer_day.parquet`: row_id, company_id, timestamp_ms, source_max_available_at_ms, max_error_rate_6h, max_latency_p95_ms_6h, max_cpu_percent_6h, max_memory_percent_6h, recent_change_count_24h, high_risk_change_count_24h, known_planned_change_count_24h, app_count, telemetry_coverage, reachable_service_count. The last field is observable context/QA metadata, excluded from the supplied model's nine-feature allowlist. Features use records available <=anchor and mappings valid+available at anchor. No label/incident identifiers in feature frame.

Feature contract detail: use direct services from each as-known customer/app link plus ONE upstream dependency hop, de-duplicate company/service pairs. Metrics window is (T-6h,T] on timestamp_ms AND available_at_ms<=T. Changes executed window (T-24h,T] AND available_at_ms<=T; high risk is risk_class='high'. Planned window (T,T+24h] on planned_start_ms with announced_ms<=T, regardless of later outcome. source_max_available_at_ms is maximum availability of used telemetry, executed changes, planned-change announcement times and included active relationship records. It must never exceed T. It does not separately collect closure timestamps from retired rows; the full history predicate enforces whether those closures are known. telemetry_coverage is fraction of distinct reachable service IDs with >=1 observed recent metric row; zero if none. app_count counts distinct as-known active apps. Labels primary incident = earliest onset then lexicographic incident ID in target window; positive label_available_at_ms = earliest availability among qualifying impact records; negative maturity = horizon_end_ms + max simulated attribution delay (72h), so last anchors whose labels are not mature at observation_end+72h are omitted/censored. Eligible = not ongoing impact; first burn-in days omitted. Impacts from one common incident may yield many clients, but the final report must count families separately.

## Validation worker API

`validate_dataset(output_dir: Path, config: dict, deep: bool=True) -> dict` with failures reported/raised, independently checks keys, FK, times, labels via impact truth, feature time bounds, nulls, raw format shape and value correspondence samples. Save report under reports only.

`run_benchmark(output_dir: Path, config: dict) -> dict` (benchmark.py). Use bounded training subsample if needed, all or representative later validation/test; natural prevalence preserved in evaluation. Baselines prevalence + hash + sklearn model on explicit feature allowlist. Calibration on validation only; final test untouched. Report operational slices and known synthetic limits, no minimum accuracy assertion. Root handles final README and source/manifest packaging.

## Determinism / recovery

Use named independent RNG streams or fixed seed offsets, stable sorting, no hash(), no wall-clock-generated IDs. Reproducible **logical contents**; gzip mtime=0 and archive stable timestamps where practical. Root maintains stage markers with config hash and file hashes; resume only matching completed stages. Library snapshots contain generator, configs, contract, status and manifests; large final data in bounded archives.
