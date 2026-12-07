# Локална лаборатория за клиентски инциденти

## Какво получаваш

Пълен детерминистичен синтетичен набор за периода **1 август – 30 октомври 2026 г.** (краят е изключен), със seed `20261204`:

| Съдържание | Записи |
|---|---:|
| Компании | 30 000 |
| Приложения | 3 000 |
| Dynatrace service entities | 6 000 |
| Hosts / ServiceNow CIs | 3 000 |
| Телеметрични редове, почасови | 12 933 943 |
| Метрични позиции в Dynatrace export, включително null стойности | 64 669 715 |
| Splunk HEC събития | 3 630 873 |
| Changes | 30 873 |
| Независими инциденти | 2 321 |
| Наблюдавани клиентски засягания | 29 075 |
| Клиентски точки за прогноза | 2 490 000 |

Има общи инфраструктурни зависимости, премествания на услуги, промени в клиентските връзки, закъснели записи, липсващи metrics, шумни безобидни пикове и внезапни откази без предвестник. Част от клиентите по засегнатите dependency paths остават незасегнати; други не докладват засягането. Label-ът означава **наблюдавано ново засягане**, не произволен topology exposure.

## Архивите

Разархивирай всичко в **една и съща директория**. Архивите се сливат в `incident_synth/`.

| Архив | Съдържание |
|---|---|
| `incident_lab_workbench.zip` | Генератор, конфигурации, документация, тестове, SQL, Kumo preparation script и готов малък dataset |
| `incident_lab_01_normalized.zip` | Целият нормализиран голям dataset: Parquet, labels, features, ground truth, отчети и manifest |
| `incident_lab_02_dynatrace.zip` | Dynatrace entities/problems и първите 45 дни сурови metrics |
| `incident_lab_03_dynatrace.zip` | Останалите 45 дни сурови Dynatrace metrics |
| `incident_lab_04_splunk_exports.zip` | Splunk HEC, CRM/CMDB CSV exports и две различни схеми на вътрешния mapping |

За работа с готовите таблици и моделите са достатъчни **workbench + 01**. За разработка на source ingestion добави 02–04. За първа проверка без голямо изтегляне стига workbench: вътре има `output/smoke`.

## Първи старт

Използвай Python 3.12 за включения dependency lock. Командите са за Linux/macOS/WSL:

```bash
cd incident_synth
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lock.txt
python -m pip install --no-deps -e .
python scripts/build_catalog.py output/full --database incident.duckdb
```

DuckDB каталогът използва external views, без да копира данните. `queries/customer_context.sql` приема `company_id` и `anchor_ms` и извлича известните към този момент приложения, услуги, хостове и CIs. Примерът е в README.md. Ако преместиш dataset-а, пресъздай каталога.

Провери целостта след разархивиране на всичките data архиви:

```bash
python -m incident_synth verify --config configs/full.json --output output/full
```

## Готови експерименти

Tabular baseline върху features, които са били налични към прогнозата:

```bash
python scripts/run_baseline.py --dataset output/full --report runs/baseline.json
```

При доставения run: ROC-AUC **0.6522**, average precision **0.02299**, при test prevalence **1.183%**. Контролата с независимо hash подреждане има ROC-AUC **0.5023**, а само броят използвани приложения — **0.6138**. При избор на най-рисковия 1% от клиентите дневно precision е **4.76%**. Това е умерен сигнал с много грешки, а не предварително нагласена почти съвършена демонстрация. Резултатите са върху симулацията и не доказват прогнозиране на реални инциденти.

Подготовката за Kumo е изпълнена и проверена:

```bash
python scripts/kumo_smoke.py --dataset output/full --output runs/kumo-prepared --prepare-only
```

В среда с инсталиран съвместим Kumo runtime можеш да опиташ:

```bash
python scripts/kumo_smoke.py --dataset output/full --output runs/kumo-fit --accelerator gpu
```

**Kumo fit/predict не е изпълняван тук.** Скриптът е консервативна проверка на engine-а върху готовите features с explicit splits. Не представяме това като вече обучен temporal relational GNN. Отделните истории и raw sources са налични за следващия relational експеримент. Кодът е съобразен с проверения архив на NVIDIA/kumo-engine, commit `3f8dcf3765c8d5b399d6609d5da1eb05cdb785f4`.

## Прегенериране и възстановяване

```bash
python -m incident_synth generate --config configs/smoke.json --output runs/my-smoke
python -m incident_synth generate --config configs/full.json --output runs/my-full
python -m incident_synth generate --config configs/full.json --output runs/my-full --resume
```

`--resume` проверява конфигурацията и хешовете на завършените етапи. Незавършеният етап се генерира отново детерминистично. След промяна на кода започни в нова output директория. Конфигурациите позволяват промяна на броя компании/приложения/услуги/хостове, дните и обема логове. Детайлите са в README.md.

## Важни граници на данните

- Всички `_ms` полета са Unix milliseconds UTC. Splunk `time` е Unix seconds с милисекундна точност.
- `timestamp_ms` на метриките е краят на измерения интервал; `available_at_ms` е кога записът е пристигнал.
- Историята на връзките пази и кога е станало известно закриването: `valid_to_known_at_ms`.
- `data/outcomes` е за labels. `data/ground_truth` е за проверка на симулатора. Не ги включвай автоматично като features.
- Предиктивната цел е ново наблюдавано клиентско засягане в `(T,T+24h]`. За окончателните labels е изчакан допълнителен максимум от 72 часа за късната атрибуция.
- Dynatrace raw данните следват избрана част от classic Environment API v2. Това не е работещ Davis engine или пълен API simulator.
- Splunk buckets са логически директории с HEC JSONL gzip и manifest. Не са native Splunk `tsidx`/journal buckets; indexer-ът ги създава при реален ingest.
- Малкият smoke dataset е за plumbing и проверки. В неговата validation част няма достатъчно събития за калибриране.

Пълният dataset мина **127 проверки**. Две независими генерирания на smoke дадоха еднакви SHA-256 за всичките 179 нормализирани и Dynatrace/Splunk файла. Осем умишлено внесени грешки бяха хванати. Подробните доказателства са в `docs/QA_EVIDENCE.json`; пълните отчети са в `output/full/reports`.
