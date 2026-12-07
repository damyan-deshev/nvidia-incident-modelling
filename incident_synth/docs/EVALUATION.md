# Customer impact forecasting

At each daily UTC anchor, the model scores the chance that a customer experiences a newly observed impact in the next 24 hours. An impact beginning exactly at the anchor counts as ongoing. An impact beginning exactly 24 hours later counts as a new onset. Multiple affected applications or incident families still produce one positive customer-day label.

## What was knowable

The model receives nine numeric inputs. Four are maximum observed error rate, p95 latency, CPU utilization and memory utilization over the preceding six hours. Three count executed changes, high-risk executed changes and announced upcoming changes over their respective 24-hour windows. The remaining two are the active application count and the fraction of reachable services with recent telemetry. A service is reachable directly through an active customer application or through one upstream service dependency from a direct service.

Each metric must complete and arrive by the decision time. Executed changes must also arrive by that time. A future planned change contributes only if its announcement was already visible. Relationship records require both validity and availability. A delayed retirement keeps the old relationship visible until its closure is known. Missing metric maxima remain null and the estimator handles them directly.

Customer identifiers, dates, incident families, change outcomes, future onsets, eligibility and attribution lags are absent from the model matrix. Tiers and incident IDs support reporting. Splunk text and raw Dynatrace JSON are available for other experiments. This tabular benchmark uses the normalized point-in-time features.

## Split and fit protocol

| Phase | Population and use |
| --- | --- |
| Training | Chronological training anchors after burn-in. Exclude ongoing impacts, split purges and anchors whose horizon plus 72-hour attribution allowance has not matured by validation start. Fit on at most 250,000 rows, chosen by a deterministic hash independent of the label. |
| Validation | Score eligible validation anchors at natural prevalence. Only the subset whose full attribution allowance ends before or at test start may fit a calibration function or select the alert threshold. |
| Primary test | Score all eligible, nonpurged test anchors. The offline observation watermark includes 72 hours after the simulation ends, allowing final negative labels to mature. |
| All-calendar test | Score every customer at every test-period anchor with the already fitted model. Includes ongoing impacts and any test-period rows removed from the primary analysis by the incident-family purge. |

A training or validation horizon that reaches the next partition boundary is purged. If one family has customer onsets on both sides of a boundary, every anchor with that family in its forecast window is purged, even when a different family is the anchor's primary event. The validator checks the exact purges and independently counts family overlaps across scored splits.

The at-risk eligibility flag reconstructs an ongoing impact from eventual attribution. A live operator can receive that attribution late. The **all-calendar test** measures the same new-onset target without an oracle at-risk filter. Its calendar population can include families seen near a neighboring split. Compare it with the primary family-separated result.

Training and calibration cohort maturity is decided from the anchor clock alone. Selecting individual positives as soon as they arrive, while waiting the full allowance for negatives, would distort prevalence near a cutoff. The three-day smoke validation period has no fully mature cohort before test start. Identity calibration applies and the validation-selected F1 threshold is undefined in that case.

## Models and operating points

The fitted model is a histogram gradient-boosted classifier with fixed hyperparameters. It runs once on the selected training cohort. Logistic recalibration on the raw log odds requires both classes, variation in scores and a positive fitted slope on mature validation data. Otherwise the raw score is retained. The highest threshold among ties for maximum validation F1 defines one operating point. Validation metrics describe the period used for calibration and threshold choice. Test results are held out.

Three controls answer different questions.

- A constant training prevalence gives a probability baseline and the tied-rank reference.
- An independent seeded hash gives a reproducible random ordering. Its numeric values represent ranks, so a Brier score is omitted.
- A smoothed training prevalence for each application count measures how much a customer’s footprint explains on its own. New application counts use the global training prevalence.

Average precision measures ranking in the imbalanced population. Its constant-score reference equals the evaluated prevalence when both classes are present. ROC AUC measures pairwise ranking. Brier score measures probability error. Results with fewer than two observed classes report undefined ranking metrics as JSON null. Empty slices report their row count.

The one-percent daily budget alerts the highest-ranked customers each day, rounding upward and breaking ties using the independent hash. It applies without threshold fitting. The report gives customer-day precision and recall, plus the number of incident families represented by any qualifying future impact and the fraction alerted at least once. For each detected family, the lead statistic uses its longest warning interval from any alerted customer anchor to that customer’s qualifying impact. The report takes the median across those families. It can differ from lead time to the root service fault. The F1-threshold family metric uses the primary incident field and is labeled accordingly.

The benchmark reports operational slices by customer tier, presence of recent execution and telemetry coverage. Correlated customers can share one failure. Counts of positive customer-days and independent incident families describe different sample sizes. The synthetic fit measures recoverable generator signal and chance variation. Real deployment performance requires independent outcomes from the target system.

## Independent checks

The deep validator checks keys, foreign keys, interval chronology and overlap, episode clocks, exposure-to-impact alignment and typed feature ranges. It independently derives every label, ongoing flag, maturity timestamp, primary family, eligibility flag and partition purge from customer impact records. All configured customers must appear exactly once at each expected anchor.

For feature recomputation, SQL selects 180 hash-sampled customer-days plus up to 60 additional rows from intervals where actual and as-known customer mapping can differ. The calculation re-traverses the historical relationships, reapplies event and arrival clocks, and compares each feature, coverage and reachable-service count against the stored values. On all rows, the latest declared source availability must precede or equal the anchor. The sampled source clock must cover the latest contributing metric arrival.

The raw-source checks compare normalized metric values with series values on three spaced days, preserve null semantics, and verify sampled HEC observations against telemetry or change records. The validator reconciles entity pages, the published Davis lifecycle and its sidecar availability clocks, bucket manifest counts and the configured base-event total. The metric and HEC content comparisons use deterministic samples. Archive hashes can verify the bytes in every delivered file.

The validation report includes a logical SHA-256 probe over the config and stable sample records in six normalized tables. A replay of the smoke run produced the same SHA-256 for each of the 179 normalized and source files in both generations. In a separate disposable smoke copy, fault injection introduced an orphaned host reference, future feature availability, a leaked target column, a wrong application count, a flipped target, a flipped eligibility flag, an incorrect purge and a mismatched raw metric. All eight produced their corresponding validation failures. The per-file SHA-256 digests, exact failed check names, runtime versions and replay command are recorded in [QA_EVIDENCE.json](QA_EVIDENCE.json).

## Reproduction

From the project directory, after installing the requirements, generate a fresh smoke or full run using the main README commands. The validation and benchmark stages write machine-readable results to `reports/validation.json` and `reports/benchmark.json` in the output directory. With a completed run, this Python snippet recomputes both reports.

```python
import json
from pathlib import Path
from incident_synth.benchmark import run_benchmark
from incident_synth.validate import validate_dataset

out = Path("output/smoke")
cfg = json.loads((out / "config.json").read_text())
validation = validate_dataset(out, cfg, deep=True)
benchmark = run_benchmark(out, cfg)
print(validation["passed"], benchmark["test"]["model_calibrated"])
```
