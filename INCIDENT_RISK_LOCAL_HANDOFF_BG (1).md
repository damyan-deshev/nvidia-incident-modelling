# Kumo customer-impact prediction — хендоф за локалния агент

**5 декември 2026 г. · Ревизия 3: Kumo mock baseline, incident evidence и автоматизирано събиране.** Продължаваш работа с Дамян върху вече създаден синтетичен data lake. Пътищата са относителни към локалната `incident_synth/`, освен при изрично обозначения Kumo source.

## 0. Посоката е определена: пренеси експеримента към Kumo

**Единствената активна развойна и изследователска посока е NVIDIA Kumo Engine.** Искаме да установим дали неговото обучение върху свързани таблици може да предсказва нов customer impact през следващите 24 часа и да преоценява риска при пристигащи change/telemetry събития.

**Започваме с mock baseline в Kumo:** реално обучение и оценка върху вече наличната синтетична история. Mock-нати са данните; training, inference и измерените резултати трябва да са действителни. Това не възобновява HGB и не означава ръчно зададени scores. Първият Kumo резултат не чака новите traces или бъдещото enterprise събиране.

**Предишният HGB опит е приключен и замразен.** Той послужи да проверим дали можем да свържем данните, времевите граници, ingestion-а, score-а и alert-а. Не добавяй HGB features, не го преобучавай или оптимизирай, не развивай неговия UI и не довършвай отделен intraday HGB експеримент. Не започвай с възпроизвеждане или визуален преглед на старото демо. Наличните му резултати могат да служат като фиксирана справка, когато условията за сравнение съвпадат.

Използвай dataset-а, mappings, labels, времевия договор и приложимия ingestion/replay код като основа за **реален Kumo fit/predict и релационен експеримент**. Запази released dataset-а и HGB v1 непроменени; необходимите адаптации и новите резултати принадлежат на отделен Kumo път. Подготовка на данни, temporal representation, честота на решенията и replay интеграция се развиват само доколкото обслужват този експеримент.

Този мандат заменя предишния roadmap с две паралелни посоки. По-старите `README.md`, `START_HERE_BG.md` и live документация описват доставеното тогава; изрази като „Optional Kumo“ и инструкции за HGB rebuild не определят текущата задача. **Не заменяй блокирал Kumo run с още работа по HGB.** Запиши конкретния blocker и продължи възможната работа по Kumo.

Изследваме стойността на Kumo. Превъзходството му, калибрираните вероятности и успешният alert не са предварително установени резултати. Отрицателен или неубедителен резултат от коректен Kumo експеримент също изпълнява изследователската цел.

## 1. Бизнес контекст и цел

Дамян изгражда среда с различно структурирани Splunk logs, Dynatrace telemetry/Smartscape/Davis, Salesforce customer records, ServiceNow CMDB и вътрешни mappings:

**customer → application → service → infrastructure/CI**, с общи upstream dependencies.

Основната идея е да оценяваме риска от **ново наблюдавано клиентско засягане през следващите 24 часа**, като нов change или нова телеметрия могат да променят оценката. Иска демонстрация на живо: пристига deployment, метриките се изменят, моделът преизчислява score-а, alert policy реагира и показваме измеримо обяснение.

Вече съществува вътрешна система за customer–application–CI mapping. Сложните ѝ ETL-и са писани от един човек; схемата се сменя често. Текущият retrieval агент първо я инспектира с два tool call-а и чак след това генерира SQL. Това е отделна, полезна retrieval функция. Predictive моделът няма доказана способност автоматично да разреши schema drift, entity resolution или липсващи mappings.

Първоначалният повод беше статията за NVIDIA Kumo Engine:
https://www.marktechpost.com/2026/12/03/nvidia-kumo-engine-open-source-relational-graph-learning/?amp=1

Дамян предостави `kumo-engine-main.zip` и настоя техническите твърдения да могат да се посочат в код/документация. Той вече има хардуер, двама стажанти и собственото си време. Комуникацията към Kane е уведомяване за експеримента; не подготвяме ново искане за funding. Точната машина за следващия локален Kumo run не е установена в този проект.

Дамян изрично поиска продължението да бъде към Kumo и да не се развива повече предишният опит. Избирай конкретните инженерни решения самостоятелно според кода и реалния runtime. Той е технически компетентен и предпочита директно разграничение между проверени резултати, изводи и хипотези.

### 1.1. Новият контекст: incident историята е учебен материал

За historical customer×T наблюдаваният нов impact в (T,T+24h] дава supervision; inputs възстановяват достъпното към T състояние. По-ранни известни incidents могат отделно да бъдат historical context. RCA, финална attribution и status corrections не стават inputs преди наличността си. Negative labels изискват узрял прозорец и подходящо наблюдение; липсата на receipt не доказва липса на impact.

След реалния Kumo baseline проверяваме допълнителни сигнали със съгласувани labels/splits: A — entities/mappings/metrics/changes и основното coverage; B — A плюс известна past-incident history; C0 — B плюс trace sampling/coverage metadata; C — C0 плюс trace-derived observations; D — C плюс log signals при отделна хипотеза. B–A проверява incident history; C–C0 проверява trace съдържанието отвъд coverage. Не създавай целия supplement като предварително условие за първия fit.

Пълният data contract, конкретните mock seed cases и английският enterprise аргумент са включени в `capture_contract/`. Новите spans, correction events и action timelines са планирана добавка, не вече генериран dataset. Синтетичната проверка установява възпроизводимост и времева коректност; enterprise стойността се проверява на реални данни.

### 1.2. Как се предвижда да идват реалните данни

**План, предоставен от Дамян:** той ще настрои scheduled tasks в Codex на лаптопите на петима колеги плюс своя — общо шест инсталации. Задачите ще събират информация при събития от системите, до които съответният човек има достъп. След това резултатите ще се дедупликират. Това е автоматизирано събиране; не планирай ръчен research като основен начин за пълнене на dataset-а. Това е заявен план на Дамян; настройването на задачите не е извършено в този чат.

**Това не е текущият фокус.** Не изграждай scheduler/collector fleet, не настройвай чужди машини и не проектирай отделна платформа за оркестрация в рамките на Kumo експеримента. Дамян поема организацията на събирането. За локалния модел е важен входният договор: автоматизирани, припокриващи се и понякога непълни exports, които трябва да могат да се обединят и използват за обучение.

Пази само необходимите следствия за данните:

- Source identity/version е различна от collector receipt: source system/tenant, native record ID и revision; отделно collector instance, capture run и кога копието е получено.
- Идентичните копия участват веднъж, със запазен произход от всички collectors. Реална корекция/status change е нова версия. Различни полета от частични exports не се пренасят назад към по-ранния receipt.
- Availability за prediction е първият доказан момент, когато **тази версия/съдържание** е достъпна по реалния scoring път. Source timestamp или по-ранно виждане на друг лаптоп не я правят автоматично налична в централния dataset.
- Липсващият запис при ограничена видимост остава unknown. Source-record dedup и групирането на различни Davis/ServiceNow records в общ incident family са различни операции.

Човешко потвърждение на неясен customer impact остава възможен качествен контрол. Не го превръщай в ръчно събиране на logs/traces. Изискването за предистория и normal/control periods остава: event-triggered export запазва наличната история, не създава липсващата.

## 2. Kumo: провереното дотук и конкретният недовършен експеримент

**Проверено дотук:** `kumo_smoke.py --prepare-only` е изпълнен върху smoke и full dataset. **Kumo fit/predict, full relational graph training и multi-GPU sizing не са изпълнявани.** Не пренасяй резултатите на HGB към твърдение за Kumo.

Adapter-ът е еднотабличен plumbing test върху вече изчислените features: `PREDICT feature_rows.target FOR EACH feature_rows.row_id`. Graph target е constant false Boolean placeholder; реалните `ENTITY1/TARGET1/SPLIT` са отделно. Проверява се parsed target exclusion; `refit_trainval=False` и `refit_full=False`. Snapshot statistics могат да видят всички staged feature anchors — adapter-ът не е строг temporal generalization benchmark и не е full-graph реализация на бизнес идеята.

В оригиналния source има конкретни опорни точки:

- `packages/kumo-engine/kumo/engine/table.py`: `Table.from_source_table` — PK/time/end-time/column selection.
- `.../graph.py`: `Graph.snapshot`; default timestamp precision е seconds, има milliseconds option. При нашите availability граници на милисекунда това трябва да бъде съзнателно съгласувано.
- `.../pquery/predictive_query.py`: model plans и training/prediction table generation.
- `.../pquery/{training_table,prediction_table}.py`: `from_source_table`.
- `.../trainer/trainer.py`: `Trainer.fit` и `Trainer.predict`.
- `packages/kumo-api/kumoapi/pquery/validated_predictive_query.py`: target exclusions.

Тези API-та не доказват автоматично нашия bitemporal semantics. Особено end time, когато е станало известно затваряне, announcement/execution и delayed attribution трябва да се разграничат в graph design. Прочети и README разграничението между engine/trainer и отделни pretrained foundation models; не предполагай, че ZIP-ът е готов pretrained incident predictor.

Еднотабличният adapter е възможен първи runtime diagnostic. Дори успешен fit през него не изпълнява основната задача: трябва да се изследва Kumo върху отношенията между клиентите, приложенията, услугите, инфраструктурата и техните събития. Не свеждай крайния експеримент до повторно обучение върху деветте HGB агрегата.

## 3. Следващата работа е Kumo

Техническата реализация е твой избор. Последователността и границите на задачата са следните:

1. **Установи работещ Kumo runtime и изпълни реални fit/predict.** Намери предоставения source и dataset-а, използвай посочения commit като начална опора, запиши реалните версии и GPU/runtime конфигурация. Еднотабличният smoke adapter може да изолира installation/API проблем, но не оставай на него. Запази действителни Kumo model artifacts и predictions. Не представяй `--prepare-only` като обучение.
2. **Изгради и обучи първия релационен Kumo baseline върху наличния mock dataset.** Представи свързаните entities, relationship histories, changes и telemetry така, че customer anchor-ът да достига релевантната информация. Проверявай реалния neighborhood/sampling, вместо да приемаш, че веригата customer–app–service–CI автоматично е видима. Започни с управляем subset при нужда, после оцени мащаба. Supervision е отделно от predictive inputs; всички видими данни трябва да спазват event time, availability и знанието за промените на mappings. Native Kumo timestamps не са достатъчно доказателство за това. Особено провери дали snapshot statistics/preprocessing не използват бъдещи anchors.
3. **Пренеси replay експеримента към Kumo inference.** При замразени обучени Kumo weights подай change, после допустимите telemetry receipts и покажи действителните му scores. Установи и реализирай как Kumo graph/snapshot/prediction inputs се обновяват; не предполагаем автоматичен live watcher или поддръжка на incremental graph mutations. Може да използваш съществуващите parsers и receipt fixtures. Нов API/UI код е оправдан само за да подаде тези събития и да покаже Kumo резултата; няма самостоятелна задача за стария интерфейс.
4. **Оцени сигнала и alert policy на отделен времеви holdout.** Запази съгласувани labels, cutoffs, maturity, splits и family handling. Отчети prevalence, PR/ROC metrics, calibration и false-alert workload при предварително определена policy. Избери Kumo calibration/threshold с validation данни, без tuning върху test или избрания demo case. Сравнявай с вече наличните HGB резултати само при еднакви cohorts и условия; иначе посочи несъпоставимостта, без нов HGB развоен цикъл. Вече разглежданият test не е ново независимо доказателство след адаптивна оптимизация върху него.

**Какво трябва да показва replay-ят:** кой клиент се оценява, моментът T и хоризонтът, кои receipts вече са налични, версията на Kumo модела, score преди/след и основанието за alert според фиксираната policy. Ако обясняваш промяна чрез ablation/attribution, измери я върху Kumo; не пренасяй HGB Shapley стойностите. Attribution към модела не доказва причинност за бъдещия инцидент. Дубликат и unrelated receipt не трябва да променят логическия customer input. Контроли за unavailable/future записи трябва да удостоверят времевата изолация.

**Часовникът е част от експеримента.** За първа сравнима проверка може да се използва fixed-T receipt-release постановката. Това още не установява реална прогноза при движещ се часовник. Ако Kumo се оценява hourly/event-driven, labels, cutoff-и, expiry, calibration и evaluation трябва да са на същата честота. Това е работа за Kumo, не покана да се развива HGB. Наричай числото probability само с ясно посочена calibration и нейния проверен обхват; иначе го показвай като model score.

**Не изискваме конкретен красив резултат.** Juniper case е възможен input fixture, не задължителен Kumo успех. Не копирай HGB cutoff-а 2.8933%, не изисквай същите проценти или crossing, не променяй generator-а и не нагласяй входовете, за да излезе alert. Ако Kumo не вдигне score или не подобри прогнозата, запиши това. Ако търсиш демонстрационен случай, отдели този подбор от held-out оценката и документирай правилото му. Calibration на обичайните snapshots не доказва calibration на изкуствено забавените replay views.

**Очаквано предаване от следващата работа:** възпроизводим Kumo код/config, dataset/source hashes, команди и runtime, graph/schema/time decisions, реални fit/predict артефакти, held-out metrics и replay trace с Kumo scores. Посочи кое е изпълнено и кое остава хипотеза. При blocker приложи точната команда, грешката, средата и възстановима точка за продължаване. Production стойността изисква последваща оценка върху реални исторически и prospective данни; synthetic успехът сам по себе си не я установява.

## 4. Откъде започва локалният агент

Първо намери `kumo-engine-main.zip` и `incident_lab_workbench.zip` или еквивалентните разархивирани дървета. Workbench-ът включва малкия smoke dataset. За голямото релационно обучение/оценка добави `incident_lab_01_normalized.zip`; raw source ZIP-овете са налични, когато ingestion/replay проверката ги изисква. HGB live ZIP е незадължителна справка или източник на reusable receipt/parser код, не задължителна първа стъпка.

За актуалната посока прочети този хендоф и `capture_contract/KUMO_CAPTURE_LOCAL_ADDENDUM.md`; пълният договор е в `capture_contract/INCIDENT_TRAINING_CAPTURE_CONTRACT_BG.md`. За съществуващите данни прочети `CONTRACT.md`, `docs/DATA_DICTIONARY.md` и `docs/EVALUATION.md`, после Kumo source/API опорите от §2. Изолирай Kumo runtime-а според действителните му изисквания. `requirements-lock.txt` и Python 3.12.16 описват проверения synthetic/HGB environment; не са доказано готов Kumo environment.

Вече наличният diagnostic entry point, **след инсталиран съвместим Kumo runtime**, е:

```bash
python scripts/kumo_smoke.py --dataset output/smoke --output runs/kumo-runtime-smoke --accelerator gpu
```

Тази команда е ориентир от съществуващия adapter, не изпълнен тук Kumo run и не финалният relational benchmark. Провери реалния runtime и коригирай Kumo интеграцията при нужда. `--prepare-only` е вече извършена подготовка; повторението ѝ само по себе си не движи задачата напред.

Поддържай новите Kumo scripts/configs/runs отделно от released data и `live_demo/` v1. Не превръщай първата стъпка в общо пренаписване на проекта. Не повтаряй старите HGB проверки без конкретна необходимост за пренесен компонент. Следващият отчет трябва да започва с това **какво реално е изпълнил Kumo и какво показва резултатът**.

## 5. Състояние на доставките

Кодът и dataset-ът са в три предишни доставки; актуалният контекст е обединен в този handoff пакет:

| Материал | Състояние и предназначение |
|---|---|
| `kumo-engine-main.zip` | Предоставеният Kumo source; отделен от нашите пакети. ZIP comment идентифицира commit `3f8dcf3765c8d5b399d6609d5da1eb05cdb785f4`; `VERSION` е `1.0.0.dev0`. |
| Synthetic Incident Lab | Завършен генератор, голям и малък dataset, validation, tabular benchmark, SQL catalog и Kumo preparation adapter. Доставен като workbench плюс четири data ZIP-а. |
| `incident_live_demo_v1.zip` | Приключен и замразен HGB опит: CPU модел, customer context, source parsers, replay, HTTP API, UI и проверки. Само справка/reusable код; няма активна задача за развитието му. **Не е изпълнен Kumo модел.** |

Дамян потвърди, че е свалил dataset доставката. Live ZIP също беше предоставен; не приемай, че вече е разархивиран. Workbench/data/live ZIP-овете имат общ top-level `incident_synth/`; текущият handoff ZIP е отделен пакет с документи и `capture_contract/`, без повторно включени данни или Kumo source. За Kumo използвай workbench-а и необходимите data архиви. Не сливай live пакета по подразбиране; при нужда прочети или копирай приложим компонент в новия Kumo път. Големият dataset е наличен за relational fit/оценка; старото демо е самостоятелен замразен артефакт.

Имената, точните размери, SHA-256 и предназначението на всички архиви са в съпътстващия **`INCIDENT_RISK_ARTIFACTS.json`**. Двете доставки са завършени; няма прекъснат training/generation процес, който трябва да се възобновява. Запазени са възстановими копия на доставките. Местоположението им на локалната машина трябва да се установи от реалните файлове.

### Документи в обединения handoff пакет

| Файл | Роля |
|---|---|
| `00_KUMO_HANDOFF_START_HERE_BG.md` | Кратко въвеждане и приоритети за свеж локален агент |
| `INCIDENT_RISK_LOCAL_HANDOFF_BG.md` | Пълният контекст и текущата посока; тази ревизия заменя предишните handoff инструкции |
| `INCIDENT_RISK_ARTIFACTS.json` | Архиви, hashes, статус и machine-readable scope |
| `capture_contract/KUMO_CAPTURE_LOCAL_ADDENDUM.md` | Проверени data gaps, конкретни fixtures и Kumo comparisons |
| `capture_contract/INCIDENT_TRAINING_CAPTURE_CONTRACT_BG.md` | Полета, clocks, outcomes, traces, sampling и data-quality договор |
| `capture_contract/incident_capture_requirements.json` | Машинно четим вариант на договора и collector context |
| `capture_contract/ENTERPRISE_INCIDENT_CAPTURE_BRIEF_EN.md` | Подготвен аргумент към екипите; не е изпращан |

Не е необходимо локалният модел да възстановява тази посока от отделните стари чатове или архиви. Файловете в текущия handoff пакет са съгласувани; по-късни изрични инструкции от Дамян имат предимство.

## 6. Синтетичният свят

Seed `20261204`, период `[2026-08-01, 2026-10-30)` UTC, 90 дни, hourly telemetry. Всички идентичности и събития са измислени.

| Обект | Брой |
|---|---:|
| Компании / приложения / услуги / hosts–CIs | 30 000 / 3 000 / 6 000 / 3 000 |
| Customer–application history rows | 89 880 |
| Telemetry rows | 12 933 943 |
| Splunk HEC events | 3 630 873 |
| Changes / независими incident families | 30 873 / 2 321 |
| Наблюдавани customer impacts | 29 075 |
| Customer-day feature rows и съответстващи labels | по 2 490 000 |

Има correlated shared failures, benign spikes, sudden failures без precursor, deployment regressions, capacity/upstream проблеми, service moves, променящи се customer mappings, ingest delays, missing metrics и промяна на режима през периода. Не всеки изложен на проблема клиент има наблюдаван impact. Генераторът е детерминистичен; целта е да упражним ingestion, time semantics и модели върху управляем свят.

Source formats: избрани Dynatrace Environment API v2 shapes за entities, metrics и problems; mock Davis lifecycle; Splunk HEC JSONL gzip в четири индекса и 360 логически директории. Това не е пълен vendor API simulator или native Splunk `tsidx`/journal storage. CRM/CMDB са обикновени CSV fixtures. `raw/internal_mapping/v1` и `v2` сменят имена на таблици/колони, със съответни `schema.json` за introspection.

Файловата карта и типовете са в `docs/DATA_DICTIONARY.md`, source границите — в `docs/source_formats.md`, генеративните зависимости — в `docs/events_design.md`. Пълният набор мина 127 проверки. Два независими smoke runs дадоха еднакви bytes за 179 нормализирани и Dynatrace/Splunk файла; осем внесени грешки бяха хванати. Не всички raw стойности са проверявани независимо: content correspondence има документирани извадки. Всички доставени payload файлове имат hashes. Доказателства: `docs/QA_EVIDENCE.json`, `output/full/reports/validation.json`.

## 7. Времеви договор и target

Това са решения, от които зависи валидността на експеримента:

- Нормализираните `_ms` часовници са Unix milliseconds UTC. Metric timestamp е **край на измерения интервал**. HEC `time` е Unix seconds.
- `available_at_ms` обозначава кога записът е бил наличен. Event time и knowledge time се филтрират отделно.
- Relationship histories имат `[valid_from_ms, valid_to_ms)` и `valid_to_known_at_ms`. As-known active при T: `available_at_ms <= T AND valid_from_ms <= T AND (valid_to_ms IS NULL OR T < valid_to_ms OR T < valid_to_known_at_ms)`. Закъсняло retirement известие не трябва да изтрива връзката по-рано.
- Target: нов **наблюдаван** customer impact с onset в `(T, T+24h]`. Onset точно в T е ongoing; точно в края на хоризонта е positive. Unreported degradation може да остане отрицателен observed-outcome label.
- Максималният attribution lag е 72 часа. Fit/calibration cohorts изчакват еднакво пълния horizon + lag; не се подбират рано пристигнали positives, докато negatives още не са узрели.
- `eligible` е ретроспективно отсъствие на ongoing impact. При късна атрибуция това може да е oracle информация. Затова отделно е оценен **all-calendar test**, без eligibility filter.
- Chronological splits: 54 train дни, 18 validation, 18 test, седем burn-in дни. Purge обхваща пресичащи хоризонти и incident families, включително непървични за даден label. Клиентите, засегнати от един общ инцидент, не са независими наблюдения.
- `data/outcomes` е за labels; `data/ground_truth` пази скритите drivers/causes. Те не са автоматични predictive inputs. End-of-run entity snapshots също не могат да заместят историческите mappings.

Canonical feature provenance `source_max_available_at_ms` обхваща използваните observations и активните opening records. Не е пълен журнал на retired-row closure timestamps; затварянията се прилагат чрез history predicate. Източник: `CONTRACT.md`, `docs/EVALUATION.md`, `features.py`, `live_replay.py`.

## 8. Карта на съществуващия код за преизползване

Тази карта е за селективно преизползване. Не е backlog за развитие на HGB демото.

| Файл / entry point | Отговорност |
|---|---|
| `src/incident_synth/live_demo.py::{ReplaySession,serve}` | Session state/alert transitions и HTTP serving; default localhost:8765. |
| `src/incident_synth/live_ingest.py::{envelope_for_receipt,parse_envelope}` | Реални Splunk HEC/Dynatrace-shaped JSON adapters; не декоративен payload preview. |
| `src/incident_synth/live_replay.py::{build_case,features_at}` | Public-only case export, as-known relationships, availability gates, features/provenance. |
| `src/incident_synth/live_model.py::{fit_frozen_model,load_frozen_model,FrozenModel}` | Freeze/load/score и exact grouped score-change attribution. |
| `scripts/build_live_demo.py` | Възпроизводим подбор на case без future customer outcomes. |
| `live_demo/{index.html,cases/default.json,model/,reports/}` | UI, компактни receipt-и, модел и доказателства. |
| `scripts/kumo_smoke.py` | Kumo runtime diagnostic от original workbench; ограничението му е описано в §2. |

HTTP: `GET /api/status`, `GET /api/health`; `POST /api/reset`, `/api/step`, `/api/duplicate`, `/api/unrelated`, `/api/custom`, `/api/ingest`. Последният приема `{format,payload,provenance}`. Dynatrace payload носи values/dimensions/measurement times; sidecar дава source identity и availability. Моделният input се строи наново при подаване. Status polling не пуска нов inference.

Identical IDs са idempotent. Conflicting IDs се отхвърлят атомично, включително спрямо withheld и future receipts; rejected input не поврежда state. Дубликат и unrelated service не изменят customer score. Custom samples се добавят, затова по-ниска стойност не изтрива шестчасовия максимум. `DEMO-` IDs и source marker обозначават injections. Session state е в паметта; рестарт/reset го възстановява от fixture. Няма production stream store, persistence, alert cooldown или continuous learning.

Пакетът мина **11 независими проверки**, включително действителен HTTP ingest. Frontend JS е изпълнен срещу реалния HTTP service с DOM test double: steps, controls, custom input, reset, autoplay. **Визуален browser layout не е проверен** — контейнерът няма Chromium binary. Това е записана граница на старата проверка, не оставаща задача за HGB v1. Няма открит неизправен model/API път при предаването.

## Приложение A. Замразеният HGB модел и измерените му резултати

**Архивен контекст, без допълнителна развойна работа. Тези числа принадлежат на HGB.**

Изпълненият модел е scikit-learn **HistGradientBoostingClassifier**, 90 iterations, до 15 leaves/tree, seed `20261204`. Обучен е върху 250 000 mature train rows с 2 677 positives, подбрани с label-independent hash. Logistic recalibration използва 449 434 mature validation rows с 4 731 positives. Точните параметри, версии, cutoff-и и source hashes са в `live_demo/model/metadata.json`.

Девет входа: четири шестчасови максимума (errors, p95 latency, CPU, memory), executed/high-risk-executed counts за 24h, известни planned changes за следващите 24h, app count и telemetry coverage. Контекстът е direct services плюс **един upstream hop**, с дедупликация по customer/service. Идентификатори и outcomes не влизат в model matrix.

Този модел научава зависимости между агрегатите. Няма learned sequence representation, pre/post-change deltas или slopes; не чете текстовите Splunk logs. Нов receipt води до нови features и inference със същите тежести. Няма обучение между натисканията в UI.

Доставеният модел е numeric JSON forest, проверяван по SHA-256 `1a602edff64b6ed89241f8b8c137c8afc37c23ee54f6bed83910d72e96272ebd`. Export scorer-ът съвпадна със sklearn точно върху всички 449 434 mature validation scores. Старите команди за повторен fit и byte-for-byte сравнение остават историческа документация; не са текуща задача. Runtime-ът използва pinned sklearn tree predictor internals, затова `requirements-lock.txt` има значение.

### Operating points — не смесвай числата

| Оценка | Резултат |
|---|---|
| Първоначален eligible test benchmark | ROC-AUC 0.6522, AP 0.02299 при prevalence 1.183%; exact top 1% **на ден** има precision 4.76%. |
| Live demo fixed threshold | Пул от mature validation scores, 99th quantile, NumPy `higher`; **unrounded score >= 0.02893255583491107**. |
| Същият fixed cutoff, all-calendar test | 540 000 customer-days; 6 388 positives; 9 775 alerts; 423 TP, 9 352 FP; **precision 4.33%, recall 6.62%, alert rate 1.81%**. |

Fixed quantile cutoff не гарантира точно 1% alerts на бъдещ ден. Има и отделен validation-F1 threshold в стария benchmark. Източници: `output/full/reports/benchmark.json`, `live_demo/reports/verification.json`. Това са резултати върху създадения симулатор; реалното predictive value остава хипотеза.

## Приложение B. Замразеният HGB replay случай

**Архивен тест на свързването на данни, inference и alert. Резултатите не са Kumo резултати и не са цели за неговите scores.**

Default case: **Juniper Group 05494, `CO-005494`**, пет приложения, тринадесет reachable services. Решение при **T = 2026-10-12 00:00 UTC**, next-24h horizon. Focal service `SERVICE-000000000000161D`, change `CHG-00024257`.

| Допусната нова информация | Score | Нов alert |
|---|---:|---|
| Initial evidence | 1.6513585869% | Не |
| High-risk deployment execution | 1.9525425427% | Не |
| Hourly sample 22:00 UTC | 1.9525425427% | Не |
| Hourly sample 23:00 UTC | 3.1869668864% | Да |

**Това е fixed-clock receipt-release experiment.** Три съществуващи, допустими към T записа първо се задържат, после се подават. Хоризонтът остава един и същ. Само напълно възстановеният snapshot е директно идентичен с историческия feature row. Междинните състояния са симулирано забавяне на информацията. Времето за презентацията не е warning lead time.

`features_at` поддържа и движещ се T, но UI/model evaluation за v1 са фиксирани. **Intraday calibration и calibration на изкуствено забавените междинни views не са установени.**

Първата telemetry увеличава latency, но score-ът остава същият. Втората вдига шестчасовия max error от 1.326% на 2.517%, а max p95 е 490.8 ms. Exact grouped Shapley contrast спрямо началото: errors +1.2443 процентни пункта, change context +0.2913, останалите групи нула. Това описва модела; не доказва deployment→incident causation. Sequential contribution на change е +0.3012 пункта; разликата спрямо груповото разпределение идва от interaction.

### Подбор и отделна outcome проверка

Търсенето използва public inputs и frozen scores за всички 540 000 calendar test anchors, без retrospective eligibility/outcome filter. 9 775 са на или над cutoff с пълните данни; 2 471 покриват recent-change и демонстрационни caps. В deterministic MD5 order са прегледани 32 anchors / четири подходящи change последователности, две crossing; приета е първата, покриваща пълния stop rule. Правилата са в `live_demo/reports/selection.json`.

Това е curated crossing example. Caps errors ≤3%, p95 ≤500ms, CPU <85%, memory <90% не са production SLOs. 2.517% errors е повишено ниво за услугата и може да е критично в друга среда.

След заключване на примера отделният audit установи: няма ongoing impact в T; нов observed impact започва **07:09:09.929 UTC**, attribution става налична **07:36:56.323 UTC**. Case selection и scoring не четат това. `live_demo/reports/retrospective.json` е отделен. Edited hypothetical inputs нямат известен outcome, дори да наподобяват историческия пример.
