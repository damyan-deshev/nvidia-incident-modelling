"""Compare two independent smoke runs, inject eight faults into a disposable copy, and record evidence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import shutil
import tempfile
import time

import duckdb

from incident_synth.io import read_frame, write_frame
from incident_synth.validate import validate_dataset


EXPECTED = {
    "fk.services.host_id.hosts": "replaced one service's host reference with a missing ID",
    "features.known_values": "set one sampled row's latest source availability to anchor plus 1 millisecond",
    "features.strict_column_allowlist": "added a target column to the feature table",
    "labels.recomputed_targets_and_maturity": "flipped one new-impact target",
    "labels.recomputed_ongoing_and_eligibility": "flipped one eligibility flag",
    "labels.exact_horizon_and_family_purges": "marked one ordinary anchor as purged",
    "recomputed_feature.app_count": "incremented one independently sampled application count",
    "raw.normalized_metric_values": "added 113 to a sampled raw request count",
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(root):
    return {p.relative_to(root).as_posix(): sha(p) for tree in ("data", "raw")
            for p in sorted((root / tree).rglob("*")) if p.is_file()}


def damage(root):
    path = root / "data/features/customer_day.parquet"
    with duckdb.connect() as con:
        first_probe = con.execute(
            "SELECT row_id FROM read_parquet(?) ORDER BY hash(row_id, 99419), row_id LIMIT 1", [str(path)]
        ).fetchone()[0]
    features = read_frame(path)
    chosen = features.row_id == first_probe
    features.loc[chosen, "app_count"] += 1
    features.loc[chosen, "source_max_available_at_ms"] = features.loc[chosen, "timestamp_ms"] + 1
    features["target"] = False
    write_frame(path, features)

    path = root / "data/labels/customer_day.parquet"
    labels = read_frame(path)
    labels.loc[0, "target"] = not labels.at[0, "target"]
    labels.loc[1, "eligible"] = not labels.at[1, "eligible"]
    unpurged = labels.index[labels.split != "purged"]
    labels.loc[unpurged[2], "split"] = "purged"
    write_frame(path, labels)

    path = root / "data/tables/services.parquet"
    services = read_frame(path)
    services.loc[0, "host_id"] = "MISSING-HOST-IN-FAULT-TEST"
    write_frame(path, services)

    path = sorted(root.glob("raw/dynatrace/metrics/day=*/query.jsonl.gz"))[0]
    with gzip.open(path, "rt") as source:
        lines = source.readlines()
    response = json.loads(lines[0])
    result = next(r for r in response["result"] if r["metricId"].endswith(".request_count"))
    result["data"][0]["values"][0] += 113
    lines[0] = json.dumps(response) + "\n"
    with gzip.open(path, "wt") as dest:
        dest.writelines(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True, help="first completed smoke run")
    parser.add_argument("--replay", type=Path, required=True, help="independently generated smoke run")
    parser.add_argument("--evidence", type=Path, required=True, help="destination JSON report")
    args = parser.parse_args()
    started = time.monotonic()
    reference, replay = args.reference.resolve(), args.replay.resolve()
    if reference == replay:
        raise ValueError("two different run directories are required")
    config = json.loads((reference / "config.json").read_text())
    if config != json.loads((replay / "config.json").read_text()):
        raise ValueError("configs differ")
    first = inventory(reference)
    second = inventory(replay)
    if first != second or not first:
        differences = sorted(k for k in first.keys() | second.keys() if first.get(k) != second.get(k))
        raise AssertionError(f"replay mismatch in {len(differences)} paths: {differences[:12]}")
    before_mutation = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="synthetic-fault-check-") as tmp:
        # Keep the original result directories and their manifests intact.
        mutated = Path(tmp) / "dataset"
        shutil.copytree(replay, mutated)
        baseline = validate_dataset(mutated, config, deep=True)
        reference_report = json.loads((reference / "reports/validation.json").read_text())
        if not reference_report["passed"] or baseline["logical_probe_sha256"] != reference_report["logical_probe_sha256"]:
            raise AssertionError("baseline logical probe mismatch")
        damage(mutated)
        try:
            validate_dataset(mutated, config, deep=True)
        except ValueError:
            failed = json.loads((mutated / "reports/validation.json").read_text())["failed_checks"]
        else:
            raise AssertionError("mutated data unexpectedly passed deep validation")
    if failed != {k: 1 for k in EXPECTED}:
        raise AssertionError(f"unexpected mutation failures: {failed}")
    project = Path(__file__).resolve().parents[1]
    sources = [*sorted((project / "src/incident_synth").glob("*.py")), project / "tests/independent_qa.py"]
    paired_hashes = json.dumps(first, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    report = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": "Two independently generated smoke outputs. File equality covers every file under data/ and raw/.",
        "invocation": [
            "Use the same Python environment and project source for both smoke generations.",
            "PYTHONPATH=src python -m incident_synth generate --config configs/smoke.json --output output/smoke",
            "PYTHONPATH=src python -m incident_synth generate --config configs/smoke.json --output output/smoke-replay",
            "PYTHONPATH=src python tests/independent_qa.py --reference output/smoke --replay output/smoke-replay --evidence docs/QA_EVIDENCE.json",
        ],
        "config": config,
        "runtime": {"python": platform.python_version(), **{p: version(p) for p in
                    ("numpy", "pandas", "pyarrow", "duckdb", "scipy", "scikit-learn")},
                    "identical_file_inventory_seconds": round(before_mutation - started, 3),
                    "clean_and_faulted_validation_seconds": round(time.monotonic() - before_mutation, 3)},
        "current_source_sha256": {p.relative_to(project).as_posix(): sha(p) for p in sources},
        "matched_file_count": len(first),
        "matched_normalized_files": sum(p.startswith("data/") for p in first),
        "matched_vendor_files": sum(p.startswith("raw/") for p in first),
        "byte_mismatches": 0,
        "sha256_of_sorted_file_digest_map": hashlib.sha256(paired_hashes).hexdigest(),
        "matched_file_sha256_for_both_runs": first,
        "matching_logical_probe_sha256": baseline["logical_probe_sha256"],
        "clean_replay_deep_check_count": len(baseline["check_violations"]),
        "clean_replay_passed": baseline["passed"],
        "injected_faults": EXPECTED,
        "observed_failed_checks": failed,
        "unexpected_failed_checks": [],
    }
    args.evidence.parent.mkdir(parents=True, exist_ok=True)
    args.evidence.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(first)} matching file hashes; {len(failed)} expected fault detections")


if __name__ == "__main__":
    main()
