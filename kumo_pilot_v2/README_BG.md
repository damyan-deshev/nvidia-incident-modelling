# Изпълним pilot — 2048 клиента

Работна директория: `/Users/damyandeshev/Downloads/nvidia-incident-modelling`.
Демо: **http://127.0.0.1:8875/**.

## Демонстрация

1. Избери **Kumo** и **Постепенно отклонение и възстановяване**.
2. Натисни **Начално състояние**. Начален score: 0,95%.
3. Натискай **Приложи следващото измерване**: change → 0,96%; telemetry 1 → 0,95%; telemetry 2 → 0,98%; telemetry 3 → 5,49%, аларма при validation праг 5,48%.
4. Monitoring остава под 3σ; в момента на първата аларма е 1,90σ. На следващата стъпка score-ът е 5,10% и alarm решението отпада. След възстановяването score-ът е 0,92%.
5. Избери **Безобиден кратък пик**: сценарият остава без Kumo аларма.
6. **Kumo + Chronos-3** използва същите receipts и отделно обучен модел. Показва действителния резултат от paired replay.

Бутоните изпълняват нов Kumo inference върху 2048 клиента. Плъзгачът преглежда запазения replay. Chronos forecasts са действително изчислени на Strix и са кеширани по input manifest на всяка стъпка. Monitoring comparator е локална адаптивна политика върху hourly данните; проверява едновременно mean/std и устойчив median/MAD критерий.

Ако сървърът е спрян:

```sh
cd /Users/damyandeshev/Downloads/nvidia-incident-modelling
.venv/bin/python kumo_pilot_v2/serve_robust_demo.py
```

Същото изпълнява `launch_demo.command`. Остави терминала отворен. Ако портът вече е зает от сървъра, отвори URL-а.

## Обучение и оценка

Кодът използва `.venv`. Зависимости: `../kumo_experiment/requirements-mac-lock.txt` и `../kumo_experiment/requirements-strix-lock.txt`. Runtime: `runtime_manifest.json`. Pinned NVIDIA source: `../kumo_experiment/vendor/`.

```sh
source .venv/bin/activate
python kumo_pilot_v2/run_kumo.py --arm K_base --accelerator mps
python kumo_pilot_v2/run_kumo.py --arm K_base --accelerator mps --seed 20261205
python kumo_pilot_v2/run_kumo.py --arm K_base --accelerator mps --seed 20261206
# След налични chronos/observations.parquet и manifest cache:
python kumo_pilot_v2/run_kumo.py --arm K_plus_chronos --accelerator mps
python kumo_pilot_v2/run_kumo.py --arm K_plus_chronos --accelerator mps --seed 20261205
python kumo_pilot_v2/run_kumo.py --arm K_plus_chronos --accelerator mps --seed 20261206
python kumo_pilot_v2/evaluate_robust_monitoring.py
python kumo_pilot_v2/compare.py
```

При наличен `model/` се зареждат съществуващите weights и се повтаря inference/evaluation. За нов fit премести съответната arm директория в архив и изпълни командата отново. Кохортата, splits, seed-овете и общите настройки са в `design.json`. Всяка двойка използва идентични общи train inputs и supervision.

## Chronos на Strix

Host: `deshev@192.168.1.117`; workspace: `/home/deshev/experiments/nvidia-incident-modelling`; ROCm container: `strix-halo-llm-finetuning`. Командите са в проектната `.venv` в контейнера.

```sh
.venv/bin/python kumo_pilot_v2/forecast.py --device cuda --dtype float16
.venv/bin/python kumo_pilot_v2/moving_replay.py --robust --arm K_plus_chronos --forecast-only
.venv/bin/python kumo_pilot_v2/moving_replay.py --robust --arm K_plus_chronos --forecast-only --control
```

`chronos/model` сочи към pinned weights от първия експеримент. `forecast.py` възстановява от input-manifest cache. Синхронизирай `chronos/` към Mac без да презаписваш локалния model symlink. `sync_forecasts.py` изпълнява това за текущите remote queue файлове. Canonical симулираните receipts са в `robust_scenario_receipts/` и са еднакви на двата host-а.

## Replay и проверки

```sh
python kumo_pilot_v2/moving_replay.py --robust --arm K_base
python kumo_pilot_v2/moving_replay.py --robust --arm K_base --control
python kumo_pilot_v2/moving_replay.py --robust --arm K_plus_chronos
python kumo_pilot_v2/moving_replay.py --robust --arm K_plus_chronos --control
python kumo_pilot_v2/validate.py --arm K_base
python kumo_pilot_v2/validate.py --arm K_plus_chronos
python kumo_pilot_v2/audit_robust_replay.py
python kumo_pilot_v2/audit_forecasts.py
python kumo_pilot_v2/replay_controls.py
python kumo_pilot_v2/build_robust_payload.py
python kumo_pilot_v2/report.py
python kumo_pilot_v2/verify_artifacts.py
```

Augmented replay на Mac използва готовия Strix cache за същите receipts. За всеки seed може да се пусне `validate.py --arm <директория>`. Проверките включват independently recomputed labels, maturity, incident-family separation, historical topology, native graph sampling, training-only encoder statistics и forecast visibility.

За самото UI демо Strix връзка не е необходима: моделите и forecast cache са локални. Strix е използван за numerical Chronos inference и пази копие на артефактите. При промяна на telemetry receipts генерирай съответните нови forecasts преди augmented replay.

## Артефакти и възстановяване

- `BUSINESS_CASE_BG.md`, `REPORT_BG.md`: измерени бизнес и технически резултати.
- `paired_comparison.json`, `workload_frontier.csv`: paired metrics, 3 seed двойки, uncertainty и workload сравнение.
- `K_*/model/`, `*_predictions.parquet`, `policy.json`: реални модели, predictions и замразени policies.
- `chronos/cache/<hash>/`: inputs, forecasts, receipts и manifest с действително generation време.
- `robust_demo/<scenario>/<arm>/`: пълни stage inputs, cohort predictions, selected-customer trace и checks.
- `robust_replay_acceptance.json`, `K_*/acceptance.json`: независими проверки.
- `STATUS.md`, `training_queue.json`, `forecast_sync.json`, `finalization.json`: recovery context.
- `finish_pilot.py`: възобновява финализацията след трите augmented обучения и remote replay forecasts.

Released source data, generator и предишните HGB/64-client резултати остават запазени. Source hashes и първоначалната среда са в `../kumo_experiment/ARTIFACT_MANIFEST.json`.
