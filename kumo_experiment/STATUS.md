# Kumo incident experiment — completed

Updated 2026-12-05T17:39:57.009929+00:00.

## Result

The requested relational baseline, paired Chronos-3 experiment and frozen-model receipt replay are complete. Read REPORT_BG.md first, then README_BG.md for commands. HGB and all 363 extracted released files remain unchanged.

- K_base = capture variant A. Official NVIDIA Kumo Engine 1.1.0; genuine 3-layer relational GNN across seven tables, with native sampled-node evidence.
- K_plus_chronos adds an eighth forecast table with exactly 18 native max/request-sum quantile columns. Coverage metadata is QA only.
- Identical model plans, seed and compute budget: 8 epochs, 32 batches/epoch, batch 64, channels 32, neighbors [32,8,8]. Saved checkpoints reach epoch 7 / global step 256.
- Hash-selected 64-customer cohort. 2,816 train / 960 mature validation / 1,152 all-calendar test anchors. Test has 17 positives and 16 distinct incident families.
- Test AP: 0.019541100 / 0.025059534. Paired AP difference +0.005518434, 95% block-bootstrap interval [-0.008692, +0.044012]. Equal workload 18 alerts: zero true alerts in both arms.
- Chronos improves test MAE versus last-value and seasonal-24h baselines on all five metrics. 77 rolling origins / 30,256 service-origins, 593.9 seconds total numerical inference. Every origin uses as-of receipts.
- All 15 base and 17 augmented acceptance checks pass. Both receipt replays pass duplicate/conflict/unrelated/future-event/future-availability/frozen-weight checks.
- Both UI buttons were exercised and completed with exit 0. Server: http://127.0.0.1:8874, PID 56074 at completion. Restart command below if needed.

## Replay

CO-001490, T=2026-10-15 00:00 UTC. Case selected by public ID hash before scores/outcomes: CHG-00025436, TM-001794-01798, TM-001794-01799. Each receipt creates a new snapshot and actual Kumo inference. Both models stay below their frozen validation alert thresholds. Chronos cache contains the separate released-telemetry views; change-only leaves numerical forecast inputs unchanged. Original compute times and actual generated_at are retained.

This is fixed-T receipt-release replay. operational_timing_audit.json separately checks a common T+60s simulated decision clock: 0/4,928 target labels change, so paired metrics remain identical. Warm numerical compute plus measured replay score path fits the budget; cold startup/transport are outside that measurement.

## Environment and ownership

- Actual root: /Users/damyandeshev/Downloads/nvidia-incident-modelling. The supplied /Users/damyande path is absent.
- MacBook Pro M4 Pro / 48 GB RAM / macOS 27.2 / Python 3.12.11 in project .venv; Torch 2.15.0 / MPS for Kumo.
- Kumo source commit: 3f8dcf3765c8d5b399d6609d5da1eb05cdb785f4, archived and extracted under vendor/. All five data/workbench ZIP hashes match handoff.
- Chronos package 3.0.0; amazon/chronos-3-base revision 82143e8cca0640097599f53020829e66423e1f20, local model files and hashes preserved.
- Chronos MPS fails on official float64 operation; CPU FP32 numerical reference works. Full forecasts ran with model-native FP16 on Strix Radeon 8060S / ROCm. Numerical device comparison is in chronos/numerical_device_check.json.
- Strix SSH: deshev@192.168.1.117, key /Users/damyandeshev/.ssh/ariadne_192_168_1_117_ed25519.
- Strix root: /home/deshev/experiments/nvidia-incident-modelling. Container strix-halo-llm-finetuning; project .venv reuses its /opt/venv PyTorch via a local .pth. No global pip installation.
- Existing Strix router/models were preserved. Before/after router health is ready, DeepSeek active, zero queued/in-flight. Forecast worker processes exited.

## Durable artifacts

- design.json, runtime_manifest.json, requirements-*-lock.txt.
- K_base/model and K_plus_chronos/model: real model bundles, Trainer.load-compatible.
- Each arm: plan.json, checkpoint_details.json, training_input.json, native_sample_audit.json, fit.json, validation/test_predictions.parquet, policy.json, evaluation.json, acceptance.json, replay/trace.json and replay/checks.json.
- chronos/cache: actual contexts, source receipts, raw predictions, derived observations and manifests. chronos/CACHE_MANIFEST.json records file hashes.
- paired_comparison.json, operational_timing_audit.json, REPORT_BG.md, ARTIFACT_MANIFEST.json.
- logs/ retains runtime failures and completed-job evidence. The first Linux run's ru_maxrss field had a byte/KiB naming error; compare.py explicitly converts those original manifests to bytes. New manifests store the native unit.
- The user supplied the missing Chronos addendum in chat. CHRONOS3_TASK_CONTEXT_BG.md records its requirements.

## Resume / reproduce

From the actual root:

```bash
source .venv/bin/activate
./kumo_experiment/run_all.sh
python kumo_experiment/serve.py
```

run_all.sh reuses existing models. For a genuinely fresh fit, archive the corresponding whole arm directory and rerun into an empty arm directory. Full Chronos generation is `python kumo_experiment/forecast.py --device cuda --dtype float16` inside the Strix container. Cache hits resume completed origins. Limited diagnostics now write separate summaries and preserve the full observations/settings.

No work remains pending for this experiment. A larger cohort or multiple training seeds would be a separately specified experiment; current final test results and generator are frozen.
