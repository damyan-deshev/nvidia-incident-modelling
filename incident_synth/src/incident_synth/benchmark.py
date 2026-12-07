"""Chronological tabular baselines for the synthetic customer-impact task."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, precision_recall_curve, roc_auc_score
from threadpoolctl import threadpool_limits

FEATURES = (
    "max_error_rate_6h", "max_latency_p95_ms_6h", "max_cpu_percent_6h",
    "max_memory_percent_6h", "recent_change_count_24h", "high_risk_change_count_24h",
    "known_planned_change_count_24h", "app_count", "telemetry_coverage",
)
TRAIN_LIMIT = 250_000


def _metrics(y, scores, probabilities=True):
    y = np.asarray(y, dtype=np.int8)
    scores = np.asarray(scores, dtype=float)
    positives = int(y.sum())
    mixed = 0 < positives < len(y)
    return {
        "n": int(len(y)),
        "positives": positives,
        "prevalence": float(y.mean()) if len(y) else None,
        "average_precision": float(average_precision_score(y, scores)) if mixed else None,
        "roc_auc": float(roc_auc_score(y, scores)) if mixed else None,
        "brier": float(brier_score_loss(y, scores)) if probabilities and len(y) else None,
    }


def _alert_threshold(y, scores):
    if not len(y) or len(np.unique(y)) < 2:
        return None
    precision, recall, thresholds = precision_recall_curve(y, scores)
    precision, recall = precision[:-1], recall[:-1]
    f1 = 2 * precision * recall / np.maximum(precision + recall, 1e-14)
    # Highest threshold among exact ties minimizes alert load.
    return float(thresholds[np.flatnonzero(f1 == f1.max())[-1]])


def _logit(scores):
    p = np.clip(scores, 1e-7, 1 - 1e-7)
    return np.log(p / (1 - p)).reshape(-1, 1)


def _alerts(frame, scores, threshold):
    if threshold is None or frame.empty:
        return None
    alerts = scores >= threshold
    y = frame.target.to_numpy(dtype=bool)
    hit = int(np.sum(alerts & y))
    families = frame.loc[y, "primary_incident_id"].nunique()
    detected = frame.loc[alerts & y, "primary_incident_id"].nunique()
    n_days = int(frame.timestamp_ms.nunique())
    return {
        "threshold": threshold, "alerts": int(alerts.sum()), "true_positive_anchors": hit,
        "precision": hit / int(alerts.sum()) if alerts.any() else None,
        "recall": hit / int(y.sum()) if y.any() else None,
        "mean_alerts_per_anchor_day": float(alerts.sum() / n_days),
        "represented_primary_incident_families": int(families),
        "alerted_primary_incident_families": int(detected),
        "primary_incident_family_recall": detected / families if families else None,
    }


def _budget(con, frame, scores):
    if frame.empty:
        return None
    alert = np.zeros(len(frame), dtype=bool)
    # Fixed workload each day. Hash tie-breaking cannot use future event IDs or targets.
    control = frame.random_score.to_numpy()
    for positions in frame.groupby("timestamp_ms", sort=False).indices.values():
        positions = np.asarray(positions)
        rank = np.lexsort((control[positions], -scores[positions]))
        alert[positions[rank[:int(np.ceil(len(positions)*0.01))]]] = True
    y = frame.target.to_numpy(dtype=bool)
    subjects = frame.loc[:, ["company_id", "timestamp_ms", "horizon_end_ms"]].assign(alerted=alert)
    con.register("decisions_in_budget", subjects)
    families, found, lead = con.execute("""WITH opportunities AS (
        SELECT i.incident_id, max((i.onset_ms-d.timestamp_ms)/3600000.) FILTER(WHERE d.alerted) AS lead_h
        FROM decisions_in_budget d JOIN impacts i ON i.company_id=d.company_id
        AND i.onset_ms>d.timestamp_ms AND i.onset_ms<=d.horizon_end_ms GROUP BY i.incident_id)
        SELECT count(*), count(lead_h), median(lead_h) FROM opportunities""").fetchone()
    con.unregister("decisions_in_budget")
    hit = int(np.sum(alert & y))
    return {"alerted_anchors": int(alert.sum()), "true_positive_anchors": hit,
            "precision": hit / int(alert.sum()), "recall": hit / int(y.sum()) if y.any() else None,
            "represented_incident_families": families, "alerted_incident_families": found,
            "incident_family_recall": found / families if families else None,
            "median_max_lead_hours_per_alerted_family": lead}


def _model_scores(model, frame, prior):
    if model is None or frame.empty:
        return np.full(len(frame), prior, dtype=float)
    with threadpool_limits(limits=2):
        return model.predict_proba(frame.loc[:, list(FEATURES)])[:, 1]


def _q(path):
    return "'" + str(path).replace("'", "''") + "'"


def run_benchmark(output_dir: Path, config: dict, report_path: Path | None = None) -> dict:
    """Fit on mature training labels, calibrate on mature validation labels, score future anchors."""
    root = Path(output_dir)
    seed = int(config["seed"]) % (2**31 - 1)
    con = duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='1GB'")
    try:
        labels = _q(root / "data/labels/customer_day.parquet")
        features = _q(root / "data/features/customer_day.parquet")
        companies = _q(root / "data/tables/companies.parquet")
        con.execute(f"CREATE VIEW l AS SELECT * FROM read_parquet({labels})")
        impacts = _q(root / "data/outcomes/customer_impacts.parquet")
        con.execute(f"CREATE VIEW impacts AS SELECT * FROM read_parquet({impacts})")
        cols = ", ".join("f." + name for name in FEATURES)
        con.execute(f"""
            CREATE VIEW population AS
            SELECT l.row_id, l.company_id, l.timestamp_ms, l.eligible, l.target, l.split, l.label_available_at_ms,
                   l.primary_incident_id, l.horizon_end_ms, c.tier, {cols},
                   hash(l.row_id, 'control', {seed}) / 18446744073709551616.0 AS random_score
            FROM l JOIN read_parquet({features}) f USING (row_id, company_id, timestamp_ms)
            JOIN read_parquet({companies}) c USING (company_id)
        """)
        day = 86_400_000
        val_cutoff = int(config["start_ms"]) + int(config["train_days"]) * day
        test_cutoff = val_cutoff + int(config["validation_days"]) * day
        # The split is purged by horizon and attribution availability is additionally enforced here.
        lag = 72 * 3_600_000
        train_where = f"split='train' AND horizon_end_ms + {lag} <= {val_cutoff} AND label_available_at_ms <= {val_cutoff}"
        val_where = f"split='validation' AND horizon_end_ms + {lag} <= {test_cutoff} AND label_available_at_ms <= {test_cutoff}"
        horizon = int(config["start_ms"]) + int(config["days"]) * day + 72 * 3_600_000
        test_where = f"split='test' AND label_available_at_ms <= {horizon}"
        counts = {}
        for split, condition in (("train", train_where), ("validation", val_where), ("test", test_where)):
            total, mature = con.execute(f"SELECT count(*), count(*) FILTER(WHERE {condition}) FROM l WHERE eligible AND split=?", [split]).fetchone()
            counts[split] = {"eligible": total, "mature_cohort_by_cutoff": mature}
        train = con.execute(f"SELECT target, {', '.join(FEATURES)} FROM population WHERE eligible AND {train_where} ORDER BY hash(row_id, 'fit', {seed}), row_id LIMIT {TRAIN_LIMIT}").df()
        report = {
            "task": "new observed customer impact within the configured horizon",
            "horizon_hours": int(config["horizon_hours"]), "seed": seed,
            "feature_allowlist": list(FEATURES), "populations": counts,
            "train_limit": TRAIN_LIMIT, "train_rows": len(train),
            "train_positives": int(train.target.sum()), "fit_label_cutoff_ms": val_cutoff,
            "calibration_label_cutoff_ms": test_cutoff, "evaluation_label_cutoff_ms": horizon,
        }
        if train.empty:
            report.update(status="insufficient_data", reason="No mature eligible training labels.")
        else:
            y_train = train.target.to_numpy(dtype=np.int8)
            prior = float(y_train.mean())
            model = None
            if len(np.unique(y_train)) == 2:
                model = HistGradientBoostingClassifier(
                    max_iter=90, learning_rate=0.075, max_leaf_nodes=15, min_samples_leaf=30,
                    l2_regularization=1.5, early_stopping=False, random_state=seed,
                )
                with threadpool_limits(limits=2):
                    model.fit(train.loc[:, list(FEATURES)], y_train)
            # Smoothed empirical risk as a function of footprint size only.
            grouped = train.groupby("app_count").target.agg(["sum", "count"])
            footprint = ((grouped["sum"] + 30*prior)/(grouped["count"] + 30)).to_dict()
            del train
            report.update(status="evaluated", model="HistGradientBoostingClassifier" if model else "constant (single-class training)", training_prevalence=prior)
            calibrator = None
            threshold = None
            for split, condition in (("validation", "split='validation'"), ("test", test_where)):
                frame = con.execute(f"SELECT * EXCLUDE (row_id, label_available_at_ms, split) FROM population WHERE eligible AND {condition} ORDER BY timestamp_ms, row_id").df()
                y = frame.target.to_numpy(dtype=np.int8)
                raw = _model_scores(model, frame, prior)
                if split == "validation":
                    mature = (frame.horizon_end_ms.to_numpy() + lag <= test_cutoff)
                    if len(np.unique(y[mature])) == 2 and np.ptp(raw[mature]) > 0:
                        candidate = LogisticRegression(C=1.0, solver="lbfgs", max_iter=200)
                        candidate.fit(_logit(raw[mature]), y[mature])
                        # A negative slope reverses rankings and indicates validation instability.
                        if candidate.coef_[0, 0] > 0:
                            calibrator = candidate
                    report["calibration"] = "validation logistic recalibration" if calibrator else "identity"
                scores = calibrator.predict_proba(_logit(raw))[:, 1] if calibrator and len(frame) else raw
                if split == "validation":
                    threshold = _alert_threshold(y[mature], scores[mature])
                split_result = {
                    "prevalence_baseline": _metrics(y, np.full(len(y), prior)),
                    "independent_hash_ranking": _metrics(y, frame.random_score, probabilities=False),
                    "app_count_only": _metrics(y, frame.app_count.map(footprint).fillna(prior)),
                    "model_raw": _metrics(y, raw), "model_calibrated": _metrics(y, scores),
                    "alerts_at_validation_f1_threshold": _alerts(frame, scores, threshold),
                }
                if split == "test":
                    split_result["top_one_percent_per_day"] = _budget(con, frame, scores)
                    masks = {"no_telemetry_6h": frame.telemetry_coverage.fillna(0) == 0,
                             "has_telemetry_6h": frame.telemetry_coverage.fillna(0) > 0,
                             "recent_execution_24h": frame.recent_change_count_24h > 0,
                             "no_recent_execution_24h": frame.recent_change_count_24h == 0}
                    for tier in sorted(frame.tier.dropna().unique()):
                        masks["customer_tier_" + str(tier)] = frame.tier == tier
                    split_result["slices"] = {name: _metrics(y[mask], scores[mask]) for name, mask in masks.items()}
                report[split] = split_result
            # Operational sensitivity: all calendar test customers, even when prior impact state
            # can only be reconstructed after attribution. The model and calibration remain fixed.
            del frame
            every = con.execute(f"""SELECT * FROM population WHERE timestamp_ms >= {test_cutoff}
                AND horizon_end_ms + {lag} <= {horizon} ORDER BY timestamp_ms,row_id""").df()
            raw_all = _model_scores(model, every, prior)
            all_scores = calibrator.predict_proba(_logit(raw_all))[:, 1] if calibrator and len(every) else raw_all
            report["all_calendar_test_anchors"] = {
                "includes_ongoing_at_anchor": int((~every.eligible).sum()),
                "includes_crossing_family_purge": int((every.split == "purged").sum()),
                "prevalence_baseline": _metrics(every.target, np.full(len(every), prior)),
                "app_count_only": _metrics(every.target, every.app_count.map(footprint).fillna(prior)),
                "model_calibrated": _metrics(every.target, all_scores),
                "top_one_percent_per_day": _budget(con, every, all_scores),
            }
    finally:
        con.close()
    dest = Path(report_path) if report_path is not None else root / "reports" / "benchmark.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    temp.replace(dest)
    return report
