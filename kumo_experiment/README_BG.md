# Kumo — възпроизводим incident experiment

Работна директория: `/Users/damyandeshev/Downloads/nvidia-incident-modelling`.
Входът `incident_synth/output/full` се използва само за четене. Кодът, моделите и резултатите от тази работа са в `kumo_experiment`.

Завършените резултати са в [REPORT_BG.md](REPORT_BG.md). Двата Kumo модела, 77-origin Chronos cache и predictions са налични. `./kumo_experiment/run_all.sh` изпълнява отново fit/predict pipeline-а, като използва наличните model bundles; празна arm директория води до нов fit.

## Изпълнение

От работната директория:

```bash
source .venv/bin/activate
python kumo_experiment/data.py
python kumo_experiment/run_kumo.py --arm K_base --accelerator mps
python kumo_experiment/validate.py
python kumo_experiment/replay.py --arm K_base --accelerator mps
```

`run_kumo.py` използва съществуващия запазен модел, ако папката `K_base/model` е налична. За нов независим fit архивирайте съответната arm директория и използвайте празна arm директория със същия design. Резултатът е действително обучение на NVIDIA Kumo Engine 1.1.0.

Chronos-3:

```bash
python kumo_experiment/forecast.py --device cpu --dtype float32 --limit 1
# Пълният изпълнен GPU път на Strix:
python kumo_experiment/forecast.py --device cuda --dtype float16
# След синхронизиране на пълния cache и observations.parquet:
python kumo_experiment/run_kumo.py --arm K_plus_chronos --accelerator mps
python kumo_experiment/replay.py --arm K_plus_chronos --accelerator mps
python kumo_experiment/validate.py --arm K_plus_chronos
python kumo_experiment/compare.py
python kumo_experiment/timing_audit.py
python kumo_experiment/report.py
```

Forecaster cache-ът се адресира по manifest на действително достъпните входове, origin и фиксираната конфигурация. Скриптът продължава след прекъсване, като прескача завършените origins. `--limit 1` записва диагностичните summaries в отделна подпапка на `chronos/diagnostics/`; пълният paired run изисква всички 77 origins.

Локален интерфейс, от работната директория:

```bash
source .venv/bin/activate
python kumo_experiment/serve.py
```

Отвори **http://127.0.0.1:8874**. Двата бутона стартират реален inference subprocess от запазения модел. Използваният forecast cache съдържа отделни input-manifest views за всяка telemetry receipt стъпка. За повторно генериране на тези views на Strix изпълни `python kumo_experiment/chronos/replay_forecasts.py` в ROCm средата и синхронизирай `chronos/cache/` обратно.

За нова Mac среда с Python 3.12:

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install --python .venv/bin/python -r kumo_experiment/requirements-mac-lock.txt
```

Source commit, Chronos revision, package pins и model hashes са в `runtime_manifest.json`. Доставените source/model файлове вече са локални; `ARTIFACT_MANIFEST.json` и `chronos/CACHE_MANIFEST.json` пазят SHA-256 на артефактите.

## Дизайн

`design.json` фиксира кохортата, clocks, sampling и бюджетите. Избрани са 64 клиента по SHA-256 на публичния им ID. Всеки ден се възстановяват действащите и известни тогава customer–application, application–service, dependency и service–host връзки. Route таблицата запазва app/service/infra отношенията и свежда пътя от customer до metric/change до три graph hops. Нормализираните имена и topology snapshots в края на симулацията не заместват тези истории.

Седем отделни Kumo таблици: customers, routes, applications, services, infrastructure, metrics, changes. Метриките са отделни часови observations за последните 6 часа. Changes са отделни announced/executed observations. Входовете не използват labels или ground truth. Всеки дневен graph component има различни ключове, така че няма преминаване към друго време през shared identity.

Кохортата съдържа 2 816 train anchors, 960 зрели validation anchors и всички 1 152 test customer-days. Не се филтрира с retrospective ongoing eligibility. Horizon + attribution allowance е 96 часа. Family purge следва released labels. Последните 7 training дни обслужват вътрешните validation/test partitions, изисквани от Kumo; външните validation/test периоди никога не влизат в training snapshot statistics. `model/model/encoders.json` съдържа числата на train редовете, проверени в `acceptance.json`.

Един фиксиран seed, един model plan, до 8 epochs × 32 batches, 32 channels, три message-passing layers. `native_sample_audit.json` записва реално семплирани nodes/edges, включително metrics и changes. Model artifacts се зареждат отново чрез `Trainer.load` за inference. Snapshot се строи наново при промени в receipts. Тежестите и обучените encoders остават запазени.

Calibration и threshold се избират върху mature external validation. Отделно се отчита еднакъв дневен бюджет `ceil(0.01 * customers)` — при 64 клиента това е 1 alert на ден. Test оценката отчита и всички qualifying incident families, без да се ограничава до primary incident ID.

## Replay

`replay_case.json` се избира по хеш на публичен change и customer ID, с две по-късни telemetry receipts. Изборът не използва scores или outcomes. Часовникът T е фиксиран; receipts, допустими към T, първо се задържат, после се освобождават. `replay/trace.json` пази реалните raw/calibrated scores, input hashes, model hash, threshold, alert и elapsed time за всяка стъпка. `receipts.py` проверява source identity/content; дубликатът е идемпотентен, конфликтният payload се отхвърля.

`replay/checks.json` проверява дубликат, конфликт, unrelated service, future event time, future availability и непроменени weights. Това е receipt-release постановка. Дневните lead-time metrics се изчисляват отделно върху историческите anchor/outcome времена.

## Chronos

Официален модел `amazon/chronos-3-base`, revision `82143e8cca0640097599f53020829e66423e1f20`, пакет `chronos-forecasting==3.0.0`. Numerical forecasting използва 168-часов равномерен context с NaN gaps и 24 бъдещи часа. Петте variates на една услуга се прогнозират заедно; `cross_learning=False` запазва независимост от състава на batch-а. Няма text steering или бъдещи covariates.

Запазват се per-step q10/q50/q90 и native max/sum quantiles. Kumo получава native max quantiles за петте метрики, request-count sum quantiles. Context coverage се пази за QA и не влиза в model features. `K_base=A`; augmented arm добавя само тези observations. Native peak hourly p95 е максимум на часовите p95. Error rates не се сумират като input feature.

Raw forecast values се пазят преди clipping; error rate се ограничава до [0,1], CPU/memory до [0,100], counts/latency до неотрицателни стойности. Отделно се отчита невалидната raw част. Evaluation използва бъдещата телеметрия само като target, а forecast входовете се филтрират и по event time, и по availability. Пазят се generated_at, processing latency, input hashes, source receipts и model/config revision.

Backtest forecasts са изчислени сега от исторически as-of inputs с допускане за simulated availability в T. Replay освобождава прогнозата след реалното изчисление или retrieval от cache за същия manifest; времената се записват. MPS inference на Chronos 3.0.0 спира при float64 операция, затова прогнозите са на Strix ROCm. Kumo се обучава на Mac MPS.

`operational_timing_audit.json` проверява допълнително общ decision clock T + 60 секунди при замразени inputs към T. Всички 4 928 labels остават същите при изместване на 24-часовия прозорец; запазен е оригиналният maturity договор. Сборът от measured warm forecast inference и replay score path е под този бюджет. Cold startup и cross-host transport се измерват отделно при бъдещ moving-clock deployment.

## Артефакти и възстановяване

- `STATUS.md` — текущ статус и следващи команди.
- `logs/` — изпълнени команди и конкретни runtime грешки.
- `K_base/`, `K_plus_chronos/` — model bundles, plans, predictions, policy, evaluation, replay.
- `chronos/cache/<hash>/` — inputs, source receipts, forecasts, observations, manifest.
- `chronos/forecast_metrics.csv` — forecast качество по период, метрика и baseline.
- `acceptance.json` — temporal/label/graph проверки.
- `requirements-kumo-lock.txt`, `requirements-strix-lock.txt` — действителни зависимости.
- `vendor/` — предоставеният source commit от официалния NVIDIA repository.

Strix mirror: `/home/deshev/experiments/nvidia-incident-modelling`. Новата `.venv` в съществуващия ROCm container ползва неговия PyTorch чрез локален `.pth`; пакетите се инсталират само в тази `.venv`. Активният LLM router не е променян.
