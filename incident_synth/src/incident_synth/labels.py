"""Derive daily customer labels using event time and delayed ascertainment."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .events import DAY, HOUR


LABEL_SCHEMA = pa.schema([
    ("row_id", pa.string()), ("company_id", pa.string()),
    ("timestamp_ms", pa.int64()), ("horizon_end_ms", pa.int64()),
    ("target", pa.bool_()), ("ongoing_impact", pa.bool_()), ("eligible", pa.bool_()),
    ("split", pa.string()), ("label_available_at_ms", pa.int64()), ("primary_incident_id", pa.string()),
])


def generate_labels(output_dir: Path, config: dict) -> dict:
    output_dir = Path(output_dir)
    data = output_dir / "data"
    companies = pd.Index(pd.read_parquet(data / "tables/companies.parquet", columns=["company_id"])
                         ["company_id"].sort_values(kind="stable"))
    n = len(companies)
    # Row IDs use the persistent company suffix, independent of input file order.
    prefixes = [f"ROW-{int(company.rsplit('-', 1)[1]):06d}-" for company in companies]
    impact_cols = ["incident_id", "company_id", "onset_ms", "end_ms", "available_at_ms"]
    impacts = pd.read_parquet(data / "outcomes/customer_impacts.parquet", columns=impact_cols)
    impacts = impacts.sort_values(["onset_ms", "incident_id"], kind="stable").reset_index(drop=True)
    onset = impacts["onset_ms"].to_numpy(np.int64)
    end = impacts["end_ms"].to_numpy(np.int64)
    available = impacts["available_at_ms"].to_numpy(np.int64)
    owner = companies.get_indexer(impacts["company_id"])
    if (owner < 0).any():
        raise ValueError("customer impact references an unknown company")
    families = impacts["incident_id"].to_numpy(dtype=object)
    start = int(config["start_ms"])
    observed_until = start + int(config["days"]) * DAY
    horizon = int(config["horizon_hours"]) * HOUR
    if horizon <= 0:
        raise ValueError("horizon_hours must be positive")
    val_at = start + int(config["train_days"]) * DAY
    test_at = val_at + int(config["validation_days"]) * DAY
    span = impacts.groupby("incident_id")["onset_ms"].agg(["min", "max"])
    crosses = ((span["min"] < val_at) & (span["max"] >= val_at)) | ((span["min"] < test_at) & (span["max"] >= test_at))
    mixed = impacts["incident_id"].isin(span.index[crosses]).to_numpy()
    max_duration = int((end - onset).max(initial=0))
    company_arrow = pa.array(companies, type=pa.string())
    path = data / "labels/customer_day.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".parquet.tmp")
    split_counts = {k: {"rows": 0, "eligible": 0, "positive_eligible": 0, "positive": 0}
                    for k in ("train", "validation", "test", "purged")}
    family_extra = 0
    horizon_purges = 0
    days = 0
    last_day = (observed_until - start - horizon) // DAY
    with pq.ParquetWriter(temp, LABEL_SCHEMA, compression="zstd",
                          use_dictionary=["company_id", "split", "primary_incident_id"]) as writer:
        for day in range(int(config["burn_in_days"]), last_day + 1):
            t = start + day * DAY
            until = t + horizon
            days += 1
            right = np.searchsorted(onset, t, side="right")
            future = slice(right, np.searchsorted(onset, until, side="right"))
            # A global maximum duration bounds the history needed to decide ongoing.
            past = slice(np.searchsorted(onset, t - max_duration, side="right"), right)
            ongoing = np.zeros(n, dtype=bool)
            ongoing[owner[past][end[past] > t]] = True
            target = np.zeros(n, dtype=bool)
            target[owner[future]] = True
            earliest_report = np.full(n, np.iinfo(np.int64).max)
            np.minimum.at(earliest_report, owner[future], available[future])
            earliest_report[~target] = until + 72 * HOUR
            primary = np.full(n, None, dtype=object)
            unique_owners, first = np.unique(owner[future], return_index=True)
            primary[unique_owners] = families[future][first]
            nominal = "train" if t < val_at else ("validation" if t < test_at else "test")
            purge_day = (nominal == "train" and until >= val_at) or (nominal == "validation" and until >= test_at)
            split = np.full(n, "purged" if purge_day else nominal, dtype=object)
            cross_family_owners = np.unique(owner[future][mixed[future]])
            if purge_day:
                horizon_purges += n
            else:
                family_extra += len(cross_family_owners)
                split[cross_family_owners] = "purged"
            for value in (nominal, "purged"):
                mask = split == value
                counts = split_counts[value]
                counts["rows"] += int(mask.sum())
                counts["eligible"] += int((mask & ~ongoing).sum())
                counts["positive_eligible"] += int((mask & ~ongoing & target).sum())
                counts["positive"] += int((mask & target).sum())
            row_suffix = f"{day:03d}"
            batch = pa.Table.from_arrays([
                pa.array([p + row_suffix for p in prefixes], type=pa.string()),
                company_arrow, pa.array(np.full(n, t, dtype=np.int64)), pa.array(np.full(n, until, dtype=np.int64)),
                pa.array(target), pa.array(ongoing), pa.array(~ongoing), pa.array(split, type=pa.string()),
                pa.array(earliest_report), pa.array(primary, type=pa.string())
            ], schema=LABEL_SCHEMA)
            writer.write_table(batch)
    temp.replace(path)
    for counts in split_counts.values():
        counts["eligible_prevalence"] = counts["positive_eligible"] / counts["eligible"] if counts["eligible"] else None
    report = {"rows": n * days, "anchors_per_company": days, "counts_by_split": split_counts,
              "horizon_purged_rows": horizon_purges, "additional_family_purged_rows": family_extra,
              "incident_families_straddling_boundaries": int(crosses.sum()), "max_attribution_lag_hours": 72}
    report_path = output_dir / "reports/labels.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_report = report_path.with_suffix(".json.tmp")
    tmp_report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_report.replace(report_path)
    return report
