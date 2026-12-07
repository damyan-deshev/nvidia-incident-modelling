# Customer-impact pilot — 2048 клиента

Изчислено: 2026-12-06T00:12:34.444024+00:00

Работещо демо: **http://127.0.0.1:8875/**. При всяка стъпка бутонът изпълнява Kumo inference от запазените weights върху 2048 клиента. Плъзгачът преглежда вече изчислените резултати.

## Какво показваме

Клиент **CO-025214**, 3 приложения, 10 услуги и 10 инфраструктурни актива. Започваме от 0.95%, прилагаме change и последователно нови hourly telemetry receipts. След 3 постъпили hourly измервания рискът става **5.49%**, над замразения validation праг **5.48%**. Максималното отклонение по свързаните услуги е **1.90σ** при monitoring граница **3σ**. През целия сценарий monitoring остава под границата. На стъпка 5 Kumo score-ът е 5.10% и решението вече е под alarm прага; след фазата на възстановяване крайният score е 0.92%. Безобидният сценарий достига 0.96% и остава без Kumo аларма.

Това е контролирано подаване на синтетична телеметрия от предходната налична история. Сценарият е избран с validation sensitivity screen; не е използван като final-test оценка. Всички scores са действителни model outputs. Границите и weights са замразени преди replay. Локалният monitoring comparator изисква всички сигнали да са под две едновременно приложени граници: mean + 3×std и median + 3×1.4826×MAD от наличната предходна история. За request count се проверяват и спадове. Задействането е незабавно. За оценка срещу Dynatrace Davis следва да се изпълни същият stream с реалната конфигурация и detector state на Davis. Официалната документация описва median/p90, абсолютни и относителни граници и load/sensitivity настройки: [Dynatrace service anomaly detection](https://docs.dynatrace.com/docs/dynatrace-intelligence/anomaly-detection/adjust-sensitivity-anomaly-detection/adjust-sensitivity-services).

При сравнение на продължителното отклонение с краткия пик в един и същ момент рискът се променя при **196 от 196 клиента**, свързани с инжектираните услуги. При **1852 от 1852 други клиента** разликата остава под 0,000001. Средната промяна при свързаните клиенти е **+1.13 процентни пункта**. Това е измерена реакция по съществуващите графови зависимости.

Контрола при същия decision clock: основният модел дава 5.49% с продължителното отклонение, 0.95% с краткия пик и 5.49% при продължителното отклонение с премахнат нов change. Подробните стойности и повторенията са в `replay_controls.json`.

## Измерена стойност върху отделения test период

**При еднакви 378 сигнала за проверка monitoring подходът засече 12 действителни клиентски засягания. Kumo, обучен върху 2.42 милиона възела от исторически графови снимки, засече 28 — 2.33 пъти повече при същия обем работа за екипа.**

18 календарни дни × 2048 клиента = **36 864 прогнози**, **443 нови клиентски засягания**, **208 incident families**. Prevalence: **1.20%**. Времевата граница и maturity са еднакви за всички модели. Следващата таблица е при еднакви **21 сигнала дневно / 378 сигнала общо**.

| Модел | AP | Brier | Точни / всички сигнали | Фалшиви сигнали | Precision | Incident families |
|---|---:|---:|---:|---:|---:|---:|
| Monitoring | 0.02462 | — | 12 / 378 | 366 | 3.17% | 11 / 208 |
| K_base | 0.03946 | 0.01171 | 28 / 378 | 350 | 7.41% | 23 / 208 |
| K_plus_chronos | 0.04053 | 0.01172 | 28 / 378 | 350 | 7.41% | 25 / 208 |

При замразения validation праг основният Kumo изпраща 263 сигнала: 22 верни и 241 фалшиви; precision 8.37%, recall 4.97%. Отделните засегнати incident families са 20 / 208. Медианният най-ранен дневен сигнал сред засечените families е 4.83 часа преди onset. Това време е измерено върху дневния test replay. Контролираното UI демо не съдържа последващ customer-impact event, от който да се измери warning lead time.

## Добавената стойност на Chronos-3

Средната разлика в AP през трите seed-а е -0.00309. За предварително определения основен seed разликата е +0.00107; 95% paired block-bootstrap интервал [-0.00376, +0.00950].

За customer-impact задачата добавената стойност на Chronos не се потвърди: два от трите seed-а имат по-слаб AP, а средният AP намалява. При основния seed броят верни сигнали при еднакъв workload е същият. Основният вариант за следващия pilot е Kumo baseline.

| Seed | Kumo AP | Kumo + Chronos AP | Разлика |
|---|---:|---:|---:|
| 20261204 | 0.03946 | 0.04053 | +0.00107 |
| 20261205 | 0.04386 | 0.03702 | -0.00685 |
| 20261206 | 0.04150 | 0.03800 | -0.00350 |

Основният seed е определен преди резултатите. Всички три seed двойки използват еднаква cohort, labels, splits, общи входни таблици, model architecture, optimizer, learning rate, scheduler и early stopping. Единственото добавено съдържание е forecast таблицата. `workload_frontier.csv` съдържа сравнение при 0,25%, 0,5%, 1%, 2%, 5% и 10% дневен workload, без пренастройване на test прагове.

В същия UI сценарий Kumo + Chronos започва от 0.92%, достига 11.74%, при собствен validation праг 8.75%. Аларма: да. Безобидният сценарий: без аларма.

## Как е обучено

Изходният synthetic lake съдържа 30 000 клиента, 3000 приложения, 6000 услуги, 3000 hosts и 90 дни история. Кохортата е първите 2048 клиента по фиксиран SHA256 ред, без избор по outcomes. В outer training има 90 112 anchors / 942 positives; от тях gradient training използва 75 776 / 802, inner checkpoint validation 12 288 / 119, inner engine test 2048 / 21. External validation: 30 720 / 341. Между train / validation / test няма общи incident families.

NVIDIA Kumo Engine 1.1.0, 3 message-passing layers, 64 channels, neighbors [32,8,8], batch 128, пълен pass от 592 batches, до 15 epochs и early stopping по inner validation loss. Шестте fit-а приключиха чрез early stopping на 7–10 пълни epochs. Историческият граф съдържа customers → routes → applications/services/hosts, metrics и changes. Общите service context features използват предходни 168 часа, отделени от последните 6 часа. Всички event и availability cutoffs се прилагат преди изграждането на snapshot. Статистиките на encoder-ите са само от outer training.

Целта е нов observed customer-impact onset в (T,T+24h]. Negative и positive labels минават еднаква maturity граница. Калибрацията и прагът са fit-нати върху external validation; моделът е избран по inner validation. Прагът задава nominal 1% validation workload. Test оценката използва вече фиксираните правила. Предишният 64-client run и HGB остават запазени.

## Forecast качество и цена

Chronos-3 base, pinned model revision `82143e8cca0640097599f53020829e66423e1f20`, package 3.0.0, готови FP16 weights на Radeon 8060S / Strix ROCm. 77 rolling origins, 339,532 service-origin прогнози, по 5 series и 24 бъдещи hourly стъпки. Quantiles 0.1/0.5/0.9, native horizon max и request-count sum. Пълното forecast сравнение с last-value и lag-24h е в `chronos/forecast_metrics.csv`: MAE, median absolute error, RMSE, pinball loss и 80% interval coverage, отделно по split и метрика.

| Метрика | Chronos MAE | Last-value MAE | Lag-24h MAE | 80% coverage |
|---|---:|---:|---:|---:|
| cpu_percent | 2.689 | 5.138 | 3.772 | 82.30% |
| error_rate | 0.121 | 0.174 | 0.181 | 82.45% |
| latency_p95_ms | 14.610 | 23.703 | 21.071 | 82.85% |
| memory_percent | 1.645 | 2.301 | 2.316 | 81.67% |
| request_count | 134.066 | 501.663 | 184.901 | 80.27% |

Latency е в ms, request_count в заявки, CPU/memory/error_rate в процентни пункта. Last-value и lag-24h са point baselines; coverage в таблицата е за Chronos.

Измерена median inference цена за origin: **32.95 s**, p95 **33.65 s**, общо **2659.4 s**. Peak process RSS: **3.84 GiB**. Forecast cache: **2.00 GiB**. Това е добавъчна цена към Kumo. Native multi-output изпълнението е сравнено с трите официални aggregation calls върху пълния service cohort: exact array equality за всички outputs.

Historical forecasts са изчислени сега от as-of inputs; manifest пази реалния generated_at. Offline comparison използва еднакъв simulated decision origin и за двата варианта. При реално обслужване Chronos прогнозата става налична след измереното изчисление. UI зарежда forecast cache за конкретните receipts и изпълнява нов Kumo inference. Cache key включва целия input manifest, включително receipts. Прогнозите от по-късен origin са недостъпни на по-ранни anchors.

За двата контролирани replay потока са изпълнени 32 стъпки с 29 различни input manifests. При нов origin измереното forecast + projection време е median 36.59 s, p95 37.49 s. След него се изпълнява Kumo; live/history.jsonl пази действителната продължителност на всяко UI преизчисление.

## Бизнес решение за следващ pilot

Има работеща техническа демонстрация и измерен сигнал за приоритизация. Следващата инвестиция е shadow pilot върху реални исторически customer-impact labels, as-of topology и telemetry/change receipts, с реалния Davis comparator и одит на actions след аларма. Бюджетът за triage се избира от workload frontier спрямо капацитета на екипа.

За икономическа оценка използвайте: **избегната загуба = засечени distinct incident families × дял с възможна навременна намеса × стойност на предотвратено засягане**. Извадете **всички triage сигнали × време за проверка × цена на времето**, compute/storage и оперативната поддръжка. Измерените бройки са горе; стойностите и ефектът от намеса се попълват от бизнеса.

## Възпроизводимост

`README_BG.md` съдържа изпълнимите команди. Модели: `K_base/model`, `K_plus_chronos/model` и още четири seed bundles. Всеки run има predictions, calibration policy, evaluation, input fingerprint и acceptance checks. `robust_replay_acceptance.json` проверява същите входове между двата replay варианта, monitoring, availability и неизменни прагове. `ARTIFACT_MANIFEST.json` съдържа SHA256 на изпълнимия код, моделите и основните резултати.
