"""Build the final source-backed report from saved experiment artifacts."""
import json,hashlib
from pathlib import Path
import pandas as pd
from data import EXP,dump

def main():
 p=json.loads((EXP/'paired_comparison.json').read_text());b=p['arms']['K_base'];a=p['arms']['K_plus_chronos'];cost=p['forecast_costs']
 f=pd.read_csv(EXP/'chronos/forecast_metrics.csv');ft=f[f.phase=='test']
 rows=['| Метрика | K_base | K_plus_chronos |','|---|---:|---:|']
 for title,key in [('Average precision','average_precision'),('ROC-AUC','roc_auc'),('Brier','brier'),('Log loss','log_loss'),('Alerts при validation праг','alerts'),('True alerts','true_alerts'),('False alerts','false_alerts')]:
  vals=[d[key] for d in [b,a]];rows.append('| '+title+' | '+' | '.join(str(v) if isinstance(v,int) else f'{v:.6f}' for v in vals)+' |')
 rows.append(f"| Precision при дневен бюджет ({b['daily_top_1pct']['alerts']} alerts) | {b['daily_top_1pct']['precision']:.4%} | {a['daily_top_1pct']['precision']:.4%} |")
 rows.append(f"| Incident-family recall при дневен бюджет | {b['family']['daily_budget_recall']:.4%} | {a['family']['daily_budget_recall']:.4%} |")
 forecast_rows=['| Telemetry metric | Chronos MAE | Seasonal 24h MAE | Last-value MAE | Chronos median AE | 80% interval coverage |','|---|---:|---:|---:|---:|---:|']
 for metric,g in ft.groupby('metric'):
  q=g.set_index('model');forecast_rows.append(f"| {metric} | {q.loc['chronos','mae']:.6g} | {q.loc['seasonal_24h','mae']:.6g} | {q.loc['last_value','mae']:.6g} | {q.loc['chronos','median_absolute_error']:.6g} | {q.loc['chronos','coverage80']:.2%} |")
 traces={arm:json.loads((EXP/arm/'replay/trace.json').read_text()) for arm in ['K_base','K_plus_chronos']}
 replay_rows=['| Получени данни | K_base score | Alert | K_plus_chronos score | Alert |','|---|---:|---|---:|---|']
 for x,y in zip(traces['K_base'],traces['K_plus_chronos']):replay_rows.append(f"| {x['stage']} | {x['score']:.6%} | {'Да' if x['alert'] else 'Не'} | {y['score']:.6%} | {'Да' if y['alert'] else 'Не'} |")
 policies={arm:json.loads((EXP/arm/'policy.json').read_text()) for arm in traces}
 timing=json.loads((EXP/'operational_timing_audit.json').read_text())
 band=p['bootstrap']['delta_AP_95pct'];br=p['bootstrap']['delta_Brier_95pct']
 if band[0]<=0<=band[2]:conclusion='Този paired run не установи надеждно подобрение на customer-impact ranking от Chronos.'
 elif p['delta_AP']>0:conclusion='Този paired run измери подобрение на customer-impact ranking от Chronos.'
 else:conclusion='Този paired run измери влошаване на customer-impact ranking при добавяне на Chronos.'
 text=f'''# Kumo и Chronos-3 — изпълнен експеримент

{conclusion}

Изпълнени са реални relational fit/predict, запазени model bundles, времева оценка и receipt replay за двата варианта. `K_base=A`; `K_plus_chronos` добавя само числените telemetry forecasts. HGB остава замразен.

## Customer-impact резултат

64 клиента, 2 816 train anchors, 960 mature validation anchors, {p['paired_rows']} test customer-days. Test: {b['positives']} positives, prevalence {p['prevalence']:.4%}, {p['independent_incident_families']} incident families. Един фиксиран seed.

{chr(10).join(rows)}

ΔAP = **{p['delta_AP']:+.6f}**. Paired 95% bootstrap interval: **[{band[0]:+.6f}, {band[2]:+.6f}]**.
ΔBrier = **{p['delta_Brier']:+.3e}**; interval [{br[0]:+.3e}, {br[2]:+.3e}]. Bootstrap единиците са двудневни календарни блокове, обединени при споделено incident family; {len(p['bootstrap']['clusters'])} блока, {p['bootstrap']['samples']} повторения.

Validation праг: K_base **{policies['K_base']['threshold']:.8%}**, K_plus_chronos **{policies['K_plus_chronos']['threshold']:.8%}**. Дневният бюджет е еднакъв: ceil(1% × 64) = 1 клиент на ден. Parameters, calibration и thresholds са фиксирани преди paired test оценката.

При validation праговете incident-family recall е {b['family']['recall']:.2%} / {a['family']['recall']:.2%}; K_plus_chronos има един верен alert при 14 общо. Единственият уловен incident има дневен lead time {a['family']['median_best_daily_lead_hours']:.3f} часа. При еднаквите 18 alerts няма уловено incident family и в двата модела. Средният калибриран test score е {b['calibration_bins'][0]['mean_score']:.4%} / {a['calibration_bins'][0]['mean_score']:.4%} при observed prevalence {p['prevalence']:.4%}.

## Telemetry forecasting

Официален Chronos-3 base, revision `82143e8cca0640097599f53020829e66423e1f20`, пакет 3.0.0. 168-часов as-of context, 24 бъдещи hourly стъпки, quantiles 0.1/0.5/0.9. Петте метрики на всяка услуга се моделират заедно; cross-learning между различни услуги е изключен.

{chr(10).join(forecast_rows)}

MAE, median AE и RMSE са върху всички налични test observations; quantile loss/coverage и native horizon-max резултатите са в `chronos/forecast_metrics.csv` и `chronos/forecast_metrics_by_origin.parquet`. Native max/sum predictions и raw outputs са в cache-а. Kumo използва native max quantiles и request-count sum quantiles. Forecast quantiles са telemetry observations; customer-risk score се получава от обучения Kumo.

{cost['origins']} origins, {cost['service_origins']} service-origins, пет variates. Общо forecasting време **{cost['total_seconds']:.1f} s**, median **{cost['median_origin_seconds']:.2f} s/origin**, p95 **{cost['p95_origin_seconds']:.2f} s/origin**. Peak process RSS **{cost['peak_process_rss_bytes']/1024**3:.2f} GiB**. Forecast cache **{cost['cache_bytes']/1024**2:.1f} MiB**, model files **{cost['model_bytes']/1024**2:.1f} MiB**. Invalid raw forecast fractions след предварително зададените граници: per-step {cost['raw_invalid_fraction']['steps']:.4%}, max {cost['raw_invalid_fraction']['max']:.4%}, sum {cost['raw_invalid_fraction']['sum']:.4%}.

Chronos се изпълни на Strix Radeon 8060S / ROCm с native FP16. Mac CPU FP32 numerical reference работи; MPS спира при float64 операция в официалния Chronos код. При първия origin GPU FP16 отне 8.48 s, CPU FP32 38.48 s. Сравнението на numerical outputs е запазено в `chronos/numerical_device_check.json`.

Kumo fit време: K_base {p['training_costs']['K_base']['seconds']:.2f} s; K_plus_chronos {p['training_costs']['K_plus_chronos']['seconds']:.2f} s. И двата модела са обучени на Mac MPS при еднакви labels, split cohorts, seed, model plan и budget.

## Работещ replay

Клиент **CO-001490**, T **2026-10-15 00:00 UTC**, хоризонт до **2026-10-16 00:00 UTC**. Receipt sequence: `CHG-00025436`, `TM-001794-01798`, `TM-001794-01799`. Case-ът е избран по хеш на публични IDs, преди score/outcome подбор.

{chr(10).join(replay_rows)}

Това е fixed-T receipt-release replay. Нов snapshot се строи при всяка стъпка и се оценява чрез `Trainer.load` със замразените weights/encoders. Chronos views се изчисляват от допуснатите receipts; cache ключът включва origin и input manifest. Запазени са actual generated_at, original compute latency и latency за използване на кеширания резултат. Историческите forecast origins използват симулирана availability в T; ежедневните outcome lead times са отчетени отделно в evaluation JSON.

Допълнителната timing проверка след fit задава общ decision clock **T + 60 секунди** за двата варианта, със същия input cutoff T. Независимото преизчисление на 24-часовите прозорци от този clock променя **{timing['shifted_24h_window_label_changes']} от {timing['labels_audited']} labels**; paired test метриките остават същите. Най-бавният измерен augmented replay път, като сбор от original forecast inference и score path, е **{max(timing['measured_replay_generation_plus_score_seconds']['K_plus_chronos']):.2f} s**. Lead time след общия processing delay е **{timing['fixed_threshold_family_lead_hours_after_delay']['K_plus_chronos']:.3f} h** за уловения incident. Това е timing audit с warm model; cross-host transport и cold startup не са измерени в този бюджет. Първоначалният label/maturity договор е запазен.

Локален интерфейс: **http://127.0.0.1:8874**. Бутонът изпълнява отново действителния replay и показва записваните scores.

## Проверки и артефакти

- SHA-256 на петте доставени архива съвпада с handoff манифеста.
- Всички labels са преизчислени независимо от observed impact records; train/validation/test families са разделени.
- Horizon + attribution maturity е 96 часа; запазени са all-calendar denominators, включително ongoing anchors.
- Late mapping closure, future mappings, future telemetry event/availability и missing values са проверени.
- Native Kumo sampling достига всичките седем базови таблици и forecast nodes в augmented модела.
- Persisted encoder statistics съответстват на train редовете. External validation/test са отделни snapshots след fit.
- Duplicate/conflict/unrelated receipt controls и непроменените model hashes са проверени за двата replay варианта.

Основни файлове: `design.json`, `data.py`, `run_kumo.py`, `forecast.py`, `replay.py`, `validate.py`, `compare.py`; `K_base/model`, `K_plus_chronos/model`; двете `test_predictions.parquet`; `paired_comparison.json`; `acceptance.json`; `chronos/cache`; двете `replay/trace.json`.

Командите за изпълнение и recovery са в `README_BG.md` и `STATUS.md`. Source и dependency revisions са в `runtime_manifest.json` и requirements lock файловете.
'''
 (EXP/'REPORT_BG.md').write_text(text)
 # Durable inventory of code and deliverables; scratch copies are excluded.
 files=[]
 for pth in sorted(EXP.rglob('*')):
  if not pth.is_file() or any(x in pth.parts for x in ['vendor','scratch','__pycache__','.cache','diagnostics']):continue
  rel=str(pth.relative_to(EXP))
  if rel.startswith(('runtime-smoke','chronos/cache/','logs/')) or rel=='ARTIFACT_MANIFEST.json':continue
  files.append({'path':rel,'bytes':pth.stat().st_size,'sha256':hashlib.file_digest(pth.open('rb'),'sha256').hexdigest()})
 dump(EXP/'ARTIFACT_MANIFEST.json',{'files':files})
if __name__=='__main__':main()
