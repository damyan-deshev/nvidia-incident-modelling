# Synthetic incident lab — final delivery

Generation, source exports, validation and the tabular reference benchmark are complete for both supplied presets. The full dataset has 30,000 companies, 3,000 applications, 6,000 services, 3,000 hosts, 90 days of hourly telemetry, 12,933,943 telemetry rows and 3,630,873 HEC log events.

The full run passed all 127 semantic checks and its manifest verified all 1,056 payload files. The smoke manifest verified all 192 payload files. Independent smoke regeneration matched 179 normalized and Dynatrace/Splunk files byte for byte; eight injected faults were detected. See the reports and docs/QA_EVIDENCE.json for scope and evidence.

Kumo preparation was run on both presets. Kumo model training/scoring was not run; the supplied adapter is a small runtime plumbing experiment on precomputed features, checked against the supplied Kumo source. It is not a completed full-graph temporal GNN experiment.

## Restore and resume

Extract the workbench and data archives into the same parent directory, preserving the incident_synth/ tree. Workbench plus archive 01 is sufficient for normalized-table experiments; archives 02–04 add source-format fixtures. The workbench also includes a small fully generated dataset.

Use Python 3.12 and requirements-lock.txt, then install this project with `python -m pip install --no-deps -e .`. Verify all extracted full files with `python -m incident_synth verify --config configs/full.json --output output/full`.

Each completed generation stage carries its config digest and output hashes in output/<preset>/.state. For a partially generated copy made using this same source version, use `python -m incident_synth generate --config configs/full.json --output output/full --resume`. Do not resume a modified generator into the delivered dataset; use a fresh output directory for experiments.

The delivered data is entirely synthetic. Model scores measure recovery of the simulation's planted signal, not real customer-incident prediction performance. README.md, START_HERE_BG.md, CONTRACT.md and docs/ contain the schema, time semantics, source boundaries and commands.
