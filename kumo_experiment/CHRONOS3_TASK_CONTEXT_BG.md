# Chronos-3 — възстановен контекст от потребителя

На 5 декември 2026 г. Дамян предостави липсващото revision-4 допълнение като текст в разговора. Изпълнителните изисквания са записани тук за продължаване.

1. Първо реален релационен Kumo baseline и point-in-time replay върху съществуващите synthetic данни. HGB е приключен и замразен.
2. После ограничен paired numerical Chronos-3 experiment. Kumo е обучаваният predictor за нов observed customer impact в (T,T+24h]; Chronos е zero-shot източник на telemetry forecasts.
3. Фиксиран outcome-independent service/customer subset с покритие на релевантния neighborhood; еднакви labels, cohorts, splits, maturity, preprocessing cutoffs и training/tuning budget между K_base и K_plus_chronos. K_base сочи към вече дефиниран A/B/C0/C/D arm; не се променят едновременно други източници.
4. Равномерна hourly решетка с явно missingness и actual availability; 24 стъпки = 24 часа. Rolling-origin forecasts за train, validation и test. Future covariates могат да бъдат само предварително известни.
5. Проверими package/model revisions. Официалният интерфейс е Chronos3Pipeline.from_pretrained / predict_df в chronos-forecasting>=3.0. Fine-tuning не се изисква. Text steering се оставя за отделен experiment.
6. Оценка спрямо предварително зададен naive/seasonal baseline: median error, quantile loss/coverage, series coverage, runtime и memory. За near-zero series не се разчита само на percentage error.
7. Native horizon aggregations, ако се използват. Max на отделните per-step quantiles не е horizon-max uncertainty. Sum има смисъл за request counts; не се третира сума на error rates като incident probability. Peak hourly p95 е максимум на часовите p95.
8. Ясна предварително избрана политика за bounded rates/utilization; запазване и отчитане на invalid raw predictions.
9. Forecast provenance: service/source IDs, origin/input cutoff/max availability, input manifest hash, horizon/target/quantile, модел/package/config revision, действителни generated_at/latency, run mode, values/missingness.
10. Симулацията на historical availability е отделна от реалното време на генериране. Replay използва прогнозата след нейното изчисление/пристигане. При fixed-T withheld receipts Chronos се преизчислява от текущо допуснатите observations; cache по input manifest.
11. Augmented Kumo се обучава отделно. Сравнение по AP/prevalence, precision при еднакъв alert workload, family recall, calibration/Brier и приложим daily lead time; отделно compute/storage/latency цена.
12. Replay през двата frozen модела: change, след него telemetry, действителни scores и фиксирана alert policy. Няма задължителен uplift или crossing. Thresholds и настройки не се избират по test/demo случая.
13. Изпълним код/config, реални artifacts/predictions/metrics/replay, възпроизводим forecast cache и paired report. Blockers и recovery context се записват. Collector fleet на шест лаптопа остава организационен контекст.

Официални източници:
- https://huggingface.co/amazon/chronos-3-base
- https://github.com/amazon-science/chronos-forecasting
- https://www.amazon.science/blog/introducing-chronos-3-steering-forecasts-with-natural-language

Първоначално посоченият /Users/damyande път е разрешен до действителния /Users/damyandeshev път. Използваните решения и ограничения са в design.json и README_BG.md.
