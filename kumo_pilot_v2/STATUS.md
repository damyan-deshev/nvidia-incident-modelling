# Pilot v2 — завършен

Всички обучения, forecasts, evaluations, paired replay и приемателни проверки са завършени. `finalization.json` и `READINESS.json` са complete. Работещо демо: http://127.0.0.1:8875/. Сървърът е отделен процес; PID и URL в server_process.json. За рестарт използвай launch_demo.command или README_BG.md.

## Резултатът за демонстрация

2048 fixed hash-selected клиента; реален NVIDIA Kumo Engine1.1.0; 2 419 856 възела от исторически графови снимки в обучението. Шест реални fit-а: K_base и K_plus_chronos за seeds20261204/05/06. Пълни592 batches/epoch; early stopping на7–10epochs. Primary seed20261204 е предварително определен.

При еднакви378 сигнала в synthetic test: Monitoring12TP/11incident families, K_base28TP/23families, K_plus28TP/25families. Test36864 anchors,443positive,208families. AP:0.039461 base /0.040533 plus за primaryseed; средната paired AP разлика през3seeds е -0.00309049. Customer-impact uplift от Chronos не се потвърди. Основният вариант за следващ pilot е K_base.

Приет сценарий CO-025214:3apps,10services,10hosts. K_base0.9529%→5.4926%, праг5.4791%, първа алармаstage4/трето ново hourly измерване, monitoring1.90sigma<3. Аларма самоstage4; наstage5score5.0963%, финал0.9203%. K_plus0.9182%→11.7385%, праг8.7481%, алармиstages5–7; първата приmonitoring2.50sigma. И двата benign потока са без аларма. Максимумmonitoringпрезrising2.7767,benign1.4022. Двата guard-а са ordinary mean/std и median/(1.4826MAD), request counts двустранно, незабавна реакция.

Демонстрацията е контролирано подаване на synthetic receipts. Изборът е вторият public-ID-hash кандидат след пълен isolated validation-origin replay; първият е запазен като rejected. Outcomes не се използват при генериране/избор. Няма customer-impact event в този UI сценарий, от който да се измерва warning lead time; lead time в REPORT_BG.md е от дневния test. Davis engine не е изпълняван; локалният monitoring comparator и реалната Dynatrace конфигурация са отделни evaluation protocols.

## Артефакти и проверки

README_BG.md: всички изпълними команди. DEMO_GUIDE_BG.md: кратък сценарий за представяне. BUSINESS_CASE_BG.md и REPORT_BG.md: измерени числа, false alerts, AP/Brier/family recall, lead time, forecast качество и разходи. workload_frontier.csv: различни triage workloads. paired_comparison.json:3pairedseeds иblockbootstrap.

K_*/model/:6frozenmodelbundles, policy.json, predictions и acceptance.json. Всички6acceptance проверки passed. forecast_acceptance.json:117cacheentries,availability/input hashes/finiteoutputs/quantileorder passed. robust_replay_acceptance.json:4×16steps,еднаквиcommoninputs,immutablepolicies,negativevolume/outlier guards,future/late receipt invariance passed. replay_controls.json:повторяемост и rising/benign/without-new-change приеднакъвclock passed. BROWSER_QA.json:16live steps задватаbaseсценария;реаленliveaugmentedalarm иsame-clockbenigncontrol. live/history.jsonl пази фактическите model executions.

Chronos77backtestorigins,339532serviceorigins,5series,24steps; всички5metricsиматпо-добърMAEотlast-value/lag24h. Numericinference на Strix, pinned revision82143e8cca0640097599f53020829e66423e1f20, package3.0.0. Median native32.95s; robustreplayforecast+projectionmedian36.59s. 32replaysteps/29uniqueinputmanifests. Cache е локален:демото не изисква Strixвръзка. За новиreceipts се генерират новиChronosforecasts; cachekeyвключвапълнияinputmanifest.

## История и възстановяване

Актуални: robust_demo/, robust_scenario_receipts/, robust_candidate.json, demo_payload.json, serve_robust_demo.py, demo_robust.html. Старите demo/, demo_candidate.json, scenario_receipts/, demo_discovery/ са mean/std-only разработката, запазена за история. Историческите spikes раздуваха std; крайният robust guard проверяваедновременнодватаcriteria. Предишният64-clientexperiment иHGBса замразени. Releasedsourceиgeneratorса запазени.

Текущите код, модели и резултати се оглеждат на Strix в /home/deshev/experiments/nvidia-incident-modelling/pilot_v2_release. Forecastcache/source са в ../kumo_pilot_v2/chronos и оригиналния projectroot. STRIX_BACKUP_VERIFICATION.json потвърждаваhash-оветена6modelbundles. SSH: deshev@192.168.1.117, ~/.ssh/ariadne_192_168_1_117_ed25519; containerstrix-halo-llm-finetuning. Sharedrouter1234не е променян.

Изчистени са само възстановими scratch/snapshots от завършени обучения/предходнискрининги следреаленENOSPC. Всички модели,inputs,predictions,trainerlogs иsourceостават. Списък:rebuildable_cache_cleanup.json. Финалният ARTIFACT_MANIFEST.json и verify_artifacts.py проверяват публикувания пакет.

Няма чакащи обучения или прогнозни jobs. Следващата работа е отделен shadow pilot с реалниданни и реаленDaviscomparison.
