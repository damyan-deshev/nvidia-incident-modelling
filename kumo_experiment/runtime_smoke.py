"""Fit a one-table Kumo smoke model on point-in-time customer-day features.

Run from the generator project:
  python scripts/kumo_smoke.py --dataset output/full --output /tmp/kumo-fit
  python scripts/kumo_smoke.py --dataset output/smoke --output /tmp/kumo-prep --prepare-only

This tests the local Kumo snapshot, manual training table, fit and scoring path.
A static row represents one precomputed customer-day anchor. The nine curated
features are the only predictors. Learning features from the original temporal
relational graph is a separate experiment. Snapshot column statistics can use
features from all staged anchors. The resulting scores are for a plumbing test.

Source contract: supplied Kumo Engine tree, VERSION 1.0.0.dev0. See
packages/kumo-engine/kumo/engine/pquery/{training_table,prediction_table}.py,
packages/kumo-api/kumoapi/pquery/validated_predictive_query.py and
packages/kumo-core/src/kumo_core/pquery.py in that tree.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "incident_synth/src"))
from incident_synth.benchmark import FEATURES
from incident_synth.io import DAY, HOUR, dump_json, write_frame

QUERY = "PREDICT feature_rows.target FOR EACH feature_rows.row_id"
SPLIT = {"train": 0, "validation": 1, "test": 2}


def _utc(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


def prepare(dataset, out, max_companies, max_anchors):
    config = json.loads((dataset / "config.json").read_text())
    seed = int(config["seed"])
    val_start = config["start_ms"] + config["train_days"] * DAY
    nominal_test = val_start + config["validation_days"] * DAY
    lag = 72 * HOUR
    # Admit at least one whole validation anchor cohort before scoring begins.
    test_start = max(nominal_test, val_start + config["horizon_hours"] * HOUR + lag)
    evaluation_cutoff = config["start_ms"] + config["days"] * DAY + lag

    with duckdb.connect() as con:
        con.execute("SET threads=2")
        for table, file in [
            ("companies", "data/tables/companies.parquet"),
            ("labels", "data/labels/customer_day.parquet"),
            ("features", "data/features/customer_day.parquet"),
        ]:
            con.read_parquet(str(dataset / file)).create_view(table)
        columns = ", ".join("f." + name for name in FEATURES)
        rows = con.execute(f"""
            WITH cohort AS (
              SELECT company_id FROM companies
              ORDER BY md5(company_id || ?), company_id LIMIT ?
            ), population AS (
              SELECT l.row_id, l.company_id, l.timestamp_ms, l.horizon_end_ms,
                     l.label_available_at_ms, l.split, l.target,
                     f.source_max_available_at_ms, {columns}
              FROM cohort c JOIN labels l USING (company_id)
              JOIN features f USING (row_id, company_id, timestamp_ms)
              WHERE l.eligible AND
                ((l.split = 'train' AND l.horizon_end_ms + ? <= ? AND l.label_available_at_ms <= ?)
                 OR (l.split = 'validation' AND l.horizon_end_ms + ? <= ? AND l.label_available_at_ms <= ?)
                 OR (l.split = 'test' AND l.timestamp_ms >= ? AND l.label_available_at_ms <= ?))
            )
            SELECT * FROM population
            QUALIFY row_number() OVER (
              PARTITION BY split ORDER BY md5(row_id || ?), row_id) <= ?
            ORDER BY timestamp_ms, company_id
        """, [f":company:{seed}", max_companies, lag, val_start, val_start,
              lag, test_start, test_start, test_start, evaluation_cutoff,
              f":anchor:{seed}", max_anchors]).df()

    if rows.row_id.duplicated().any() or rows.row_id.isna().any():
        raise ValueError("Duplicate or missing row IDs in the joined anchor table")
    if (rows.source_max_available_at_ms > rows.timestamp_ms).any():
        raise ValueError("Source availability exceeds an anchor cutoff")
    if set(rows.split) != set(SPLIT):
        raise ValueError("No mature rows in at least one split; check split durations or cohort limits")
    if rows.loc[rows.split.eq("train"), "target"].nunique() != 2:
        raise ValueError("Training cohort has one class; increase the company/anchor limits")

    # PQL needs a typed target column. Its value is constant across every split.
    graph_source = rows.loc[:, ["row_id", *FEATURES]].assign(target=False)
    label_source = rows.loc[:, ["row_id", "target"]].rename(columns={"row_id": "ENTITY1", "target": "TARGET1"})
    label_source["SPLIT"] = rows.split.map(SPLIT).astype("int64")
    test_ids = label_source.loc[label_source.SPLIT.eq(2), ["ENTITY1"]]
    write_frame(out / "source/feature_rows.parquet", graph_source)
    write_frame(out / "supervision/training_rows.parquet", label_source)
    write_frame(out / "supervision/test_population.parquet", test_ids)
    write_frame(out / "anchor_audit.parquet", rows.loc[:, [
        "row_id", "company_id", "timestamp_ms", "horizon_end_ms", "label_available_at_ms",
        "source_max_available_at_ms", "split"]])

    summary = dict(
        status="prepared", query=QUERY, source_version="1.0.0.dev0",
        graph_features=list(FEATURES), graph_target="constant false Boolean placeholder",
        split_column=SPLIT, source_seed=seed, max_companies=max_companies,
        max_anchors_per_split=max_anchors, selected_companies=int(rows.company_id.nunique()),
        original_validation_start_utc=_utc(val_start), original_test_start_utc=_utc(nominal_test),
        effective_test_start_utc=_utc(test_start), validation_attribution_window_hours=72,
        test_start_adjusted=(test_start != nominal_test), evaluation_cutoff_utc=_utc(evaluation_cutoff),
        splits={
            name: dict(rows=len(sub), positives=int(sub.target.sum()),
                       first_anchor_utc=_utc(int(sub.timestamp_ms.min())),
                       last_anchor_utc=_utc(int(sub.timestamp_ms.max())))
            for name, sub in rows.groupby("split")
        },
    )
    dump_json(out / "preparation.json", summary)
    print(json.dumps(summary, indent=2))
    return test_ids


def fit(out, test_ids, epochs, accelerator):
    try:
        from kumo.engine import (
            FileConnector, Graph, PredictionTable, PredictiveQuery, Table, Trainer,
            TrainingTable, __version__, configure,
        )
        from kumoapi.model_plan import RunMode
        from kumoapi.train import TrainingTableSpec
    except ImportError as exc:
        raise SystemExit(
            f"Kumo runtime import failed ({exc}). Preparation succeeded. "
            "Run this script in an environment containing the compatible local Kumo Engine runtime."
        ) from exc

    configure(scratch_dir=str(out / "kumo-scratch"))
    graph_files = FileConnector(root_dir=str(out / "source"))
    rows = Table.from_source_table(graph_files["feature_rows"], primary_key="row_id")
    graph = Graph(tables={"feature_rows": rows})
    graph.validate()
    query = PredictiveQuery(graph, QUERY)
    query.validate()
    if query.get_task_type().value != "binary_classification":
        raise RuntimeError("The expression must resolve to binary classification")
    # Inspect the exact parsed exclusion that the pinned engine uses when it
    # computes feature_columns; fail closed if a newer engine changes this API.
    excluded = query._parsed.query.get_exclude_cols_dict()
    if "target" not in excluded.get("feature_rows", ()):
        raise RuntimeError("Kumo did not exclude the query target from model features")
    snapshot = graph.snapshot()

    supervision = FileConnector(root_dir=str(out / "supervision"))
    spec = TrainingTableSpec(split_col="SPLIT")
    training = TrainingTable.from_source_table(
        supervision["training_rows.parquet"], spec, pq=query, snapshot=snapshot)
    plan = query.suggest_model_plan(snapshot, run_mode=RunMode.FAST, train_table_spec=spec)
    plan.training_job.num_experiments = 1
    plan.training_job.manual_seed = 0
    plan.training_job.refit_trainval = False
    plan.training_job.refit_full = False
    plan.training_job.pruning = None
    plan.training_job.disable_explain = True
    plan.training_job.disable_compilation = True
    # Validation cohorts can legitimately have no positives. Loss is defined
    # there and is suitable for checkpoint selection in this plumbing test.
    plan.training_job.metrics = ["acc"]
    plan.training_job.tune_metric = "loss"
    plan.optimization.max_epochs = epochs
    plan.optimization.min_steps_per_epoch = 1
    plan.optimization.max_steps_per_epoch = 32
    plan.optimization.batch_size = [128]
    trainer = Trainer(plan, accelerator=accelerator)
    result = trainer.fit(training, snapshot=snapshot)
    population = PredictionTable.from_source_table(
        supervision["test_population.parquet"], pq=query, snapshot=snapshot)
    scores = trainer.predict(population, snapshot=snapshot, binary_classification_threshold=0.5).frame
    if not scores.ENTITY.is_unique or set(scores.ENTITY) != set(test_ids.ENTITY1):
        raise RuntimeError("Kumo predictions do not match the requested test IDs")
    if not scores["True_PROB"].between(0.0, 1.0).all():
        raise RuntimeError("Invalid binary prediction probabilities")
    write_frame(out / "test_predictions.parquet", scores)
    report = dict(status="fitted_and_scored", engine_version=__version__, query=QUERY,
                  accelerator=accelerator, max_epochs=epochs, run_mode="fast", num_experiments=1,
                  refit_trainval=False, refit_full=False, excluded=excluded, test_rows=len(scores),
                  metrics={k: float(v) if math.isfinite(v) else None for k, v in result.metrics.items()})
    dump_json(out / "fit.json", report)
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, required=True, help="Generated dataset root with config.json and data/")
    parser.add_argument("--output", type=Path, required=True, help="Fresh working directory outside the dataset")
    parser.add_argument("--max-companies", type=int, default=512)
    parser.add_argument("--max-anchors-per-split", type=int, default=2048)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--accelerator", choices=["cpu", "gpu", "mps", "auto"], default="cpu")
    parser.add_argument("--prepare-only", action="store_true", help="Build and validate the source projections only")
    args = parser.parse_args()
    dataset = args.dataset.resolve()
    out = args.output.resolve()
    if min(args.max_companies, args.max_anchors_per_split, args.epochs) < 1:
        parser.error("Company, anchor and epoch limits must be positive")
    if out.is_relative_to(dataset) or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        parser.error("Choose an empty output directory outside the input dataset")
    out.mkdir(parents=True, exist_ok=True)
    test_ids = prepare(dataset, out, args.max_companies, args.max_anchors_per_split)
    if not args.prepare_only:
        fit(out, test_ids, args.epochs, args.accelerator)


if __name__ == "__main__":
    main()
