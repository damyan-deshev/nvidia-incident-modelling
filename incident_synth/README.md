# Synthetic Incident Lab

A deterministic fictional enterprise for building customer-impact prediction and retrieval pipelines. The full preset has 30,000 companies, 3,000 applications, 6,000 services, 3,000 hosts, 90 days of hourly service telemetry and 3.6 million base log events. It includes actual impact labels, noisy precursors, benign spikes, sudden failures, delayed ingestion, dependency propagation and changing mappings.

**All companies, accounts, infrastructure, events and outcomes are synthetic.** The simulation tests integration and whether a model recovers the deliberately planted signal. Its benchmark cannot establish prediction quality on a real estate.

## Start with the delivered files

Extract the workbench and whichever data archives you need into the same parent directory. They all contain one `incident_synth/` directory. The workbench includes a small fully generated dataset in `output/smoke`. Data archive 01 alone contains all normalized full data, labels, features and reports. The Dynatrace and Splunk archives add the source-format ingestion fixtures.

```bash
cd incident_synth
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lock.txt
python -m pip install --no-deps -e .
python -m incident_synth verify --config configs/full.json --output output/full
```

The lock file records the tested dependency versions. The lab was executed on Python 3.12.16; source supports Python 3.11+, while individual locked dependencies may impose a stricter minimum. Use Python 3.12 for the supplied lock. Windows users can use the equivalent virtual-environment activation or WSL2. No GPU is required to generate, query, validate or run the included tabular baseline.

`verify` checks all files in the manifest, so extract all data archives before a complete verification. Missing optional raw source archives are reported as missing; this does not prevent use of normalized data. `DOWNLOADS.json` lists the archive SHA-256 values.

## Explore through DuckDB

```bash
python scripts/build_catalog.py output/full --database incident.duckdb
```

This creates external views, not another copy of the lake. Schemas separate `observed`, `telemetry`, `features`, `labels`, `outcomes` and `ground_truth`. The catalog records absolute paths; rebuild it after moving the dataset. Example customer lookup:

```python
from pathlib import Path
import duckdb
with duckdb.connect('incident.duckdb', read_only=True) as db:
    print(db.execute(Path('queries/customer_context.sql').read_text(), {
        'company_id': 'CO-000001', 'anchor_ms': 1786147200000
    }).df())
```

The anchor is 2026-08-08 00:00 UTC. The query reconstructs the known customer → application → service → host/CI context. A delayed mapping closure does not erase the old mapping before the update arrives.

## Run a baseline

```bash
python scripts/run_baseline.py --dataset output/full --report runs/baseline.json
```

This fits a bounded HistGradientBoosting model on nine explicit as-of features, calibrates using mature validation labels and evaluates the later test period. Comparators include constant prevalence, independent hash ranking and application-count-only risk. The report includes all-customer calendar evaluation, family-level counts and a fixed daily 1% alert budget. New reports remain outside the verified dataset.

The bundled full run has test prevalence 1.183%, model ROC-AUC 0.6522 and average precision 0.02299. Hash ranking gives ROC-AUC 0.5023; app-count-only risk gives 0.6138. The 1% daily alert budget has precision 4.76% and catches about 4.03% of positive eligible anchors. These are **synthetic reference measurements from the supplied model**, not Kumo results, a production success claim or a target to optimize the generator around.

The smoke dataset is for integration, not reliable discrimination/calibration estimation: it has very few independent outcomes and no mature validation calibration cohort.

## Optional Kumo plumbing test

```bash
python scripts/kumo_smoke.py --dataset output/full --output runs/kumo-prepared --prepare-only
```

In a separate environment with the compatible Kumo runtime installed:

```bash
python scripts/kumo_smoke.py --dataset output/full --output runs/kumo-fit --accelerator gpu
```

The adapter was checked against supplied NVIDIA/kumo-engine commit `3f8dcf3765c8d5b399d6609d5da1eb05cdb785f4` (tree VERSION `1.0.0.dev0`). Preparation was executed on smoke and full data. **A Kumo training/scoring run was not executed in this environment.**

This optional smoke test models precomputed customer-day features with manual splits. It does not claim to train directly over the original temporal relational graph. The graph contains only feature rows and a constant placeholder for PQL binding; real targets are in a separate supervision table, and the script checks that Kumo excludes the placeholder from features. Both refit switches are disabled. The static graph's feature statistics can use all staged anchors, so this is a runtime plumbing test rather than a strict deployment-grade model comparison. Small-smoke boundary adjustment is explicitly recorded in `preparation.json`.

For a full relational experiment, use the raw histories and availability clocks, shorten customer-to-metric paths deliberately, and inspect sampled neighborhoods before claiming the model sees the relevant evidence. Customer labels refer to onset; customer attribution can arrive later. Do not copy the full outcome table into a historical feature graph under onset time.

## Regenerate, scale and resume

```bash
python -m incident_synth generate --config configs/smoke.json --output runs/new-smoke
python -m incident_synth generate --config configs/full.json --output runs/new-full
python -m incident_synth generate --config configs/full.json --output runs/new-full --resume
```

Copy and edit a config to scale companies, apps, services, hosts, duration and logs/day. Keep at least one service per app and two hosts. `step_minutes` must divide 1,440. Metric volumes scale with services × days × intervals/day. Custom miniature datasets can lack positives or mature calibration labels; reports state that explicitly.

Each completed stage has its config digest and checksums. `--resume` refuses mismatched configs and missing or modified completed outputs. A partially completed stage is regenerated using its independent deterministic seed stream. Run stage subsets with `--stages topology,events,telemetry` as needed, maintaining dependencies. Resume assumes the same generator version; choose a fresh output directory after changing code. Do not modify the delivered data in place when experimenting.

## Data boundaries and clocks

- All normalized `_ms` fields are Unix milliseconds UTC. Metric timestamps mark the end of the completed interval. HEC `time` is fractional Unix seconds.
- `available_at_ms` records ingestion/knowledge time. Feature generation uses both event-window and availability checks.
- Histories use `[valid_from_ms, valid_to_ms)`. `valid_to_known_at_ms` preserves delayed knowledge of closure. Physical placement and as-known topology can differ temporarily.
- `data/outcomes/customer_impacts.parquet` contains observed customer impacts, not every exposed customer. Unreported degradation is not a positive observed-outcome label.
- `data/ground_truth` contains private driver episodes, causal links and simulation outcomes. Keep it out of feature inputs; it exists for auditing and experiment design.
- Labels use new onset in `(anchor, anchor+24h]`. They include ongoing state, maturity and split metadata. `eligible` is a retrospective gold at-risk population; the benchmark also reports all-calendar test anchors without that selection.
- The observation period is 2026-08-01 through 2026-10-30, exclusive. Labels are finalized with an additional 72-hour attribution allowance. This does not make those future reports available as features.
- The raw entity export is an end-of-period snapshot; it must not be used as historical truth. Source metrics are end-of-run exports; join the supplied availability provenance for replay.

## Source fixtures

Dynatrace files mimic selected classic Environment API v2 entity, metric-query and problem-list shapes. Metric keys are custom synthetic service metrics. The data does not run Davis or promise every vendor endpoint/field. Splunk files use HEC event envelopes across application JSON, proxy text, infrastructure syslog-style messages and change audits. The 360 logical bucket directories contain gzip import files and manifests; they are not native `tsidx`/journal bucket storage.

Additional CSV exports mimic familiar CRM Account and CMDB column names. They are ordinary import fixtures, not a Salesforce/ServiceNow API implementation. Two internal mapping snapshots deliberately rename the tables and columns at different as-of dates; their `schema.json` files let an introspection agent discover the change.

Read `docs/source_formats.md`, `docs/events_design.md`, `docs/EVALUATION.md`, `docs/DATA_DICTIONARY.md` and `docs/QA_EVIDENCE.json` for details. The source-format guide links the exact first-party documentation used.

## Validation and known limits

The full run passed 127 checks: primary/foreign keys, intervals, exact labels, maturity and split purges, range checks, independent as-of feature reconstruction, source-format/value probes and vendor lifecycle accounting. Logical/content checks use both exhaustive SQL assertions and documented samples. Every delivered data file has a SHA-256 digest.

Independent smoke generation produced identical bytes for 179 normalized and Dynatrace/Splunk files. Eight injected faults were all caught. Re-run the portable check with:

```bash
python tests/independent_qa.py --help
```

Real systems have more complex application semantics, measurement distributions, customer behavior and incident processes. The generator is intentionally explicit and editable. It is suitable for local pipeline development, replay, integration, scaling experiments and controlled model comparisons; evidence of real predictive value must come from real historical and prospective outcomes.
