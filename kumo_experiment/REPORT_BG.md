# Kumo и Chronos-3 — изпълнен експеримент

Този paired run не установи надеждно подобрение на customer-impact ranking от Chronos.

Изпълнени са реални relational fit/predict, запазени model bundles, времева оценка и receipt replay за двата варианта. `K_base=A`; `K_plus_chronos` добавя само числените telemetry forecasts. HGB остава замразен.

## Customer-impact резултат

64 клиента, 2 816 train anchors, 960 mature validation anchors, 1152 test customer-days. Test: 17 positives, prevalence 1.4757%, 16 incident families. Един фиксиран seed.

| Метрика | K_base | K_plus_chronos |
|---|---:|---:|
| Average precision | 0.019541 | 0.025060 |
| ROC-AUC | 0.589997 | 0.594610 |
| Brier | 0.014580 | 0.014580 |
| Log loss | 0.078874 | 0.078879 |
| Alerts при validation праг | 1 | 14 |
| True alerts | 0 | 1 |
| False alerts | 1 | 13 |
| Precision при дневен бюджет (18 alerts) | 0.0000% | 0.0000% |
| Incident-family recall при дневен бюджет | 0.0000% | 0.0000% |

ΔAP = **+0.005518**. Paired 95% bootstrap interval: **[-0.008692, +0.044012]**.
ΔBrier = **+8.463e-08**; interval [-7.015e-07, +8.571e-07]. Bootstrap единиците са двудневни календарни блокове, обединени при споделено incident family; 9 блока, 1000 повторения.

Validation праг: K_base **0.85246731%**, K_plus_chronos **0.84538730%**. Дневният бюджет е еднакъв: ceil(1% × 64) = 1 клиент на ден. Parameters, calibration и thresholds са фиксирани преди paired test оценката.

При validation праговете incident-family recall е 0.00% / 6.25%; K_plus_chronos има един верен alert при 14 общо. Единственият уловен incident има дневен lead time 4.720 часа. При еднаквите 18 alerts няма уловено incident family и в двата модела. Средният калибриран test score е 0.8327% / 0.8325% при observed prevalence 1.4757%.

## Telemetry forecasting

Официален Chronos-3 base, revision `82143e8cca0640097599f53020829e66423e1f20`, пакет 3.0.0. 168-часов as-of context, 24 бъдещи hourly стъпки, quantiles 0.1/0.5/0.9. Петте метрики на всяка услуга се моделират заедно; cross-learning между различни услуги е изключен.

| Telemetry metric | Chronos MAE | Seasonal 24h MAE | Last-value MAE | Chronos median AE | 80% interval coverage |
|---|---:|---:|---:|---:|---:|
| cpu_percent | 2.71441 | 3.81771 | 5.18081 | 2.23087 | 82.26% |
| error_rate | 0.00129753 | 0.00196955 | 0.00183368 | 0.00057978 | 82.45% |
| latency_p95_ms | 15.2989 | 22.2439 | 24.3481 | 9.22887 | 82.81% |
| memory_percent | 1.65829 | 2.33449 | 2.30584 | 1.37348 | 81.63% |
| request_count | 134.215 | 184.6 | 501.561 | 76.7955 | 80.32% |

MAE, median AE и RMSE са върху всички налични test observations; quantile loss/coverage и native horizon-max резултатите са в `chronos/forecast_metrics.csv` и `chronos/forecast_metrics_by_origin.parquet`. Native max/sum predictions и raw outputs са в cache-а. Kumo използва native max quantiles и request-count sum quantiles. Forecast quantiles са telemetry observations; customer-risk score се получава от обучения Kumo.

77 origins, 30256 service-origins, пет variates. Общо forecasting време **593.9 s**, median **7.73 s/origin**, p95 **7.84 s/origin**. Peak process RSS **2.30 GiB**. Forecast cache **198.8 MiB**, model files **902.9 MiB**. Invalid raw forecast fractions след предварително зададените граници: per-step 0.0029%, max 0.0110%, sum 0.0007%.

Chronos се изпълни на Strix Radeon 8060S / ROCm с native FP16. Mac CPU FP32 numerical reference работи; MPS спира при float64 операция в официалния Chronos код. При първия origin GPU FP16 отне 8.48 s, CPU FP32 38.48 s. Сравнението на numerical outputs е запазено в `chronos/numerical_device_check.json`.

Kumo fit време: K_base 20.10 s; K_plus_chronos 20.69 s. И двата модела са обучени на Mac MPS при еднакви labels, split cohorts, seed, model plan и budget.

## Работещ replay

Клиент **CO-001490**, T **2026-10-15 00:00 UTC**, хоризонт до **2026-10-16 00:00 UTC**. Receipt sequence: `CHG-00025436`, `TM-001794-01798`, `TM-001794-01799`. Case-ът е избран по хеш на публични IDs, преди score/outcome подбор.

| Получени данни | K_base score | Alert | K_plus_chronos score | Alert |
|---|---:|---|---:|---|
| initial | 0.836695% | Не | 0.833581% | Не |
| change | 0.837122% | Не | 0.833625% | Не |
| telemetry_1 | 0.836004% | Не | 0.833453% | Не |
| telemetry_2 | 0.834855% | Не | 0.833457% | Не |

Това е fixed-T receipt-release replay. Нов snapshot се строи при всяка стъпка и се оценява чрез `Trainer.load` със замразените weights/encoders. Chronos views се изчисляват от допуснатите receipts; cache ключът включва origin и input manifest. Запазени са actual generated_at, original compute latency и latency за използване на кеширания резултат. Историческите forecast origins използват симулирана availability в T; ежедневните outcome lead times са отчетени отделно в evaluation JSON.

Допълнителната timing проверка след fit задава общ decision clock **T + 60 секунди** за двата варианта, със същия input cutoff T. Независимото преизчисление на 24-часовите прозорци от този clock променя **0 от 4928 labels**; paired test метриките остават същите. Най-бавният измерен augmented replay път, като сбор от original forecast inference и score path, е **10.70 s**. Lead time след общия processing delay е **4.704 h** за уловения incident. Това е timing audit с warm model; cross-host transport и cold startup не са измерени в този бюджет. Първоначалният label/maturity договор е запазен.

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
