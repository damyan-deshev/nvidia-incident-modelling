# Customer incident risk: Kumo + Chronos

Reproducible synthetic pilot: 2,048 customers, relational Kumo training, three seeds per arm, Chronos-3 telemetry forecasts, evaluation and frozen-model replay.

## Download everything without Hugging Face

Open **Releases → transport-v1**. Download all `project.tar.gz.part*` files and `SHA256SUMS`. Additional Chronos models are separately packaged (Large, Small, Mini, Tiny); Base is already in the project archive.

Using GitHub CLI:

```sh
gh release download transport-v1 --repo damyan-deshev/nvidia-incident-modelling --dir download
cd download
shasum -a 256 -c SHA256SUMS
cat project.tar.gz.part* | tar xz
```

On Windows use WSL for these commands and the Python runtime. To extract an optional model, e.g. Large:

```sh
cat chronos-3-large.tar.gz.part* | tar xz
```

All model weights are local. Chronos Base is at `repo/kumo_experiment/chronos/model`; pass the extracted directory to `Chronos3Pipeline.from_pretrained` for another size. `upstream.json` records each additional model's exact revision; its `SHA256SUMS` verifies the files.

## Python environment and demo

Use Python 3.12 and create a fresh `.venv`. Original platform dependency locks are under `kumo_experiment/requirements-*-lock.txt`. The Mac environment itself and temporary live inference scratch were excluded from transport. The complete experiment data, checkpoints, forecast caches, replay inputs, results, original ZIPs and pinned source are in the release.

```sh
cd repo
python3.12 -m venv .venv
source .venv/bin/activate
pip install kumo-engine==1.1.0 chronos-forecasting==3.0.0 pandas pyarrow scikit-learn
python kumo_pilot_v2/serve_robust_demo.py
```

Open http://127.0.0.1:8875/. The original interactive inference uses `accelerator='mps'` in `kumo_pilot_v2/demo_step_robust.py`. On Linux/WSL change that argument to `accelerator='cpu'` or `'cuda'` before live inference; saved replay is available immediately. Dependency installation uses PyPI; model downloads from Hugging Face are unnecessary.

Start with [pilot instructions](kumo_pilot_v2/README_BG.md), [business case](kumo_pilot_v2/BUSINESS_CASE_BG.md) and [report](kumo_pilot_v2/REPORT_BG.md).

At 378 alerts: monitoring detected 12 positive customer anchors, Kumo 28, Kumo+Chronos 28. Across three seeds Chronos did not provide consistent customer-impact uplift. Forecast accuracy improved on the evaluated telemetry. Additional Chronos sizes are supplied for future experiments; the completed pilot used Base.

Upstream code/model licenses and attribution are retained in the archive. Kumo: https://github.com/NVIDIA/kumo-engine . Chronos: https://github.com/amazon-science/chronos-forecasting . Chronos models are Apache-2.0.
