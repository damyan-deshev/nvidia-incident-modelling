#!/usr/bin/env python3
"""Build a DuckDB catalog of external Parquet views.

Run `python scripts/build_catalog.py output/full --database incident.duckdb`.
The views record absolute dataset paths. Rebuild the catalog with --replace if
the extracted dataset moves. See queries/customer_context.sql for a parameterized query.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb


def identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def literal(value: Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def build_catalog(dataset: Path, database: Path, replace: bool = False) -> int:
    data = dataset.expanduser().resolve() / "data"
    database = database.expanduser().absolute()
    if not replace and database.exists():
        raise FileExistsError(f"database already exists at {database}; pass --replace to rebuild")
    if database.suffix.casefold() == ".parquet" and database.resolve().is_relative_to(data):
        raise ValueError(f"the catalog path would overlap the source Parquet dataset at {database}")

    # Keep evaluation targets and private simulator state outside observed and features.
    schemas = {"observed": "tables", "features": "features", "labels": "labels",
               "outcomes": "outcomes", "ground_truth": "ground_truth"}
    views = []
    for schema, folder in schemas.items():
        paths = sorted((data / folder).glob("*.parquet"))
        if not paths:
            raise FileNotFoundError(f"no Parquet tables found under {data / folder}")
        views.extend((schema, path.stem, path) for path in paths)
    metrics = data / "telemetry/day=*/metrics.parquet"
    if next(data.glob("telemetry/day=*/metrics.parquet"), None) is None:
        raise FileNotFoundError(f"no telemetry partitions match {metrics}")

    database.parent.mkdir(parents=True, exist_ok=True)
    # Build beside the destination so an error keeps a pre-existing catalog intact.
    with TemporaryDirectory(prefix="incident-catalog-", dir=database.parent) as stage:
        temporary = Path(stage) / "new.duckdb"
        with duckdb.connect(str(temporary)) as db:
            for schema in (*schemas, "telemetry"):
                db.execute(f"CREATE SCHEMA {identifier(schema)}")
            for schema, name, path in views:
                db.execute(f"CREATE VIEW {identifier(schema)}.{identifier(name)} AS "
                           f"SELECT * FROM read_parquet({literal(path)}, hive_partitioning=false)")
            db.execute("CREATE VIEW telemetry.metrics AS SELECT * FROM "
                       f"read_parquet({literal(metrics)}, hive_partitioning=true)")
        if replace:
            os.replace(temporary, database)
        else:
            # Atomically publish without overwriting a catalog created by another process.
            os.link(temporary, database)
    return len(views) + 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", type=Path, help="extracted dataset root containing data/")
    parser.add_argument("--database", type=Path, required=True, help="DuckDB catalog file to create")
    parser.add_argument("--replace", action="store_true", help="atomically replace an existing catalog")
    args = parser.parse_args()
    try:
        count = build_catalog(args.dataset, args.database, args.replace)
    except (OSError, ValueError, duckdb.Error) as exc:
        parser.exit(1, f"build_catalog: {exc}\n")
    print(f"Created {count} external Parquet views in {args.database}")


if __name__ == "__main__":
    main()
