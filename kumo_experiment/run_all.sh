#!/bin/zsh
set -euo pipefail
cd "${0:A:h:h}"
source .venv/bin/activate
python kumo_experiment/data.py
python kumo_experiment/run_kumo.py --arm K_base --accelerator mps
python kumo_experiment/validate.py --arm K_base
python kumo_experiment/replay.py --arm K_base --accelerator mps
python - <<'PY'
import json
from pathlib import Path
import pandas as pd
p=Path('kumo_experiment/chronos/observations.parquet')
if not p.exists() or pd.read_parquet(p).origin_ms.nunique()!=77:
 raise SystemExit('Complete the 77-origin Chronos job and synchronize its cache before the paired run. See README_BG.md.')
PY
python kumo_experiment/run_kumo.py --arm K_plus_chronos --accelerator mps
python kumo_experiment/validate.py --arm K_plus_chronos
python kumo_experiment/replay.py --arm K_plus_chronos --accelerator mps
python kumo_experiment/compare.py
python kumo_experiment/timing_audit.py
python kumo_experiment/report.py
