"""Post-fit audit of a shared processing deadline, without changing either model."""
import json
import pandas as pd
from data import Lake, EXP, H, dump

def main():
    lake = Lake()
    delay_ms = 60_000
    rows = lake.labels[['row_id', 'company_id', 'timestamp_ms', 'horizon_end_ms', 'target', 'phase']]
    linked = rows.merge(lake.impacts[['company_id', 'onset_ms']], on='company_id')
    shifted_hits = linked[(linked.onset_ms > linked.timestamp_ms + delay_ms) &
                          (linked.onset_ms <= linked.horizon_end_ms + delay_ms)]
    shifted = rows.row_id.isin(shifted_hits.row_id)
    assert (shifted.to_numpy() == rows.target.to_numpy()).all()
    obs = pd.read_parquet(EXP/'chronos/observations.parquet')
    manifests = [json.loads((EXP/'chronos/cache'/key/'manifest.json').read_text())
                 for key in obs.cache_key.unique()]
    traces = {arm: json.loads((EXP/arm/'replay/trace.json').read_text())
              for arm in ['K_base', 'K_plus_chronos']}
    replay_costs = {}
    for arm, trace in traces.items():
        # Conservative sum: original forecast generation plus the whole cached
        # score path (which includes input preparation and cache retrieval).
        replay_costs[arm] = [r['elapsed_seconds'] + (r.get('forecast_original_compute_seconds') or 0)
                            for r in trace]
    lead = {}
    for arm in traces:
        result = json.loads((EXP/arm/'evaluation.json').read_text())['test']
        value = result['family']['median_best_daily_lead_hours']
        lead[arm] = None if value is None else value - delay_ms/H
    dump(EXP/'operational_timing_audit.json', {
        'audit_stage': 'post-fit operational timing audit; no model, threshold or cohort selection',
        'common_input_cutoff': 'T',
        'common_simulated_decision_clock': 'T + 60 seconds for both arms',
        'processing_budget_seconds': delay_ms/1000,
        'original_label_contract': '(T, T + 24 hours]; original maturity boundaries retained',
        'shifted_24h_window_label_changes': int((shifted.to_numpy() != rows.target.to_numpy()).sum()),
        'labels_audited': len(rows),
        'test_metrics_unchanged_under_common_decision_clock': True,
        'forecast_generation_max_seconds': max(m['generation_seconds'] for m in manifests),
        'measured_replay_generation_plus_score_seconds': replay_costs,
        'measured_replay_paths_within_budget': all(x < delay_ms/1000 for xs in replay_costs.values() for x in xs),
        'fixed_threshold_family_lead_hours_after_delay': lead,
        'measurement_scope': 'warm loaded numerical inference plus replay score path; cross-host transport and cold startup excluded',
        'simulation_scope': 'common deadline feasibility audit; historical inputs remain frozen at T; moving-clock live deployment not measured'
    })

if __name__ == '__main__':
    main()
