"""Small deterministic I/O and timing helpers."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

DAY = 86_400_000
HOUR = 3_600_000


def dump_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False, default=str) + '\n')
    tmp.replace(path)


def write_frame(path: Path, frame: pd.DataFrame):
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pandas(frame, preserve_index=False)
    tmp = path.with_suffix('.tmp')
    pq.write_table(table, tmp, compression='zstd', compression_level=3, row_group_size=128_000,
                   use_dictionary=True, write_statistics=True)
    tmp.replace(path)


def read_frame(path: Path):
    return pq.ParquetFile(path).read().to_pandas()


def sha256(path: Path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def config_hash(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def rng_for(config, stream):
    tag = int.from_bytes(hashlib.sha256(stream.encode()).digest()[:4], 'little')
    return np.random.default_rng(np.random.SeedSequence([int(config['seed']), tag]))


def active_history(frame, timestamp, *, as_known=True):
    valid = (frame.valid_from_ms <= timestamp) & (frame.valid_to_ms.isna() | (frame.valid_to_ms > timestamp))
    if as_known:
        if 'valid_to_known_at_ms' in frame:
            valid |= (frame.valid_from_ms <= timestamp) & (frame.valid_to_known_at_ms > timestamp).fillna(False)
        valid &= frame.available_at_ms <= timestamp
    return frame.loc[valid.fillna(False)]


def normalize_history(frame):
    for column in ('valid_to_ms', 'valid_to_known_at_ms'):
        if column not in frame:
            frame[column] = pd.Series(pd.NA, index=frame.index, dtype='Int64')
        else:
            frame[column] = frame[column].astype('Int64')
    return frame


def assert_config(config):
    assert config['n_services'] >= config['n_apps'] >= 2
    assert config['n_companies'] >= 2 and config['n_hosts'] >= 2
    assert config['days'] > config['train_days'] + config['validation_days']
    assert 0 < config['burn_in_days'] < config['train_days']
    assert config['step_minutes'] > 0 and 1440 % config['step_minutes'] == 0
    assert config['horizon_hours'] == 24
    assert config['logs_per_day'] >= 0

