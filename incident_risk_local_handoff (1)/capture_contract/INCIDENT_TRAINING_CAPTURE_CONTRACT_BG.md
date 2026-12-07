# Данни около инцидент за обучение с Kumo

Дата: 5 декември 2026 г. • Версия 1.1 • Предложение за пилот и enterprise стандарт

## 1. Цел и граници

Да можем да възстановим за клиент C и исторически момент T: кои приложения и услуги е използвал; какво е било състоянието им; какво е било известно на прогнозиращата система; започнало ли е ново наблюдавано клиентско засягане в (T,T+24h].

Основното изискване е **непрекъсната история плюс автоматично запазване на evidence при инцидент плюс потвърден, версиониран customer impact**. Incident-triggered collection сама не създава предистория и не дава нормалната популация за сравнение. Distributed request traces са част от evidence, заедно с metrics, logs, changes, mappings и customer outcomes.

**Проверено:** Kumo поддържа temporal training examples и custom training tables; точните входни времена и защита от leakage остават изискване към данните [S1, S2]. Сегашният mock има hourly metrics, HEC logs, Davis-shaped lifecycle и исторически mappings, но няма request-level distributed spans. Реален Kumo fit/predict върху него още не е изпълнен. Предишният HGB опит остава замразен.

**Предложение:** таблиците, SOP, пилотните периоди и acceptance criteria по-долу са наш дизайн. Не са задължителна vendor схема и не са вече внедрена политика.

**Хипотеза за проверка:** историческите dependencies, incident history и trace-derived observations добавят предиктивен сигнал за customer impact. Синтетичната проверка валидира plumbing и времеви договор; полезността в enterprise се измерва на реална история и после в shadow режим.

### Уточнение за изпълнението: автоматизирани collectors

Дамян предвижда scheduled tasks в Codex на лаптопите на петима колеги плюс своя, общо шест. Те ще събират данни при events от системите, до които съответният човек има достъп; после exports ще се дедупликират. Това е планираният начин за получаване на evidence, а не задача за ръчно извличане от шестима души. Няма разгърнати от нас задачи. Scheduler/laptop setup не е фокус на Kumo експеримента.

Предложеният договор е независим от конкретния транспорт. Запазваме source identity/version и отделен receipt за всяко collector наблюдение: collector instance, capture run, observed/collected time и първа наличност по scoring пътя. Canonical event се брои веднъж, с произхода на всички идентични копия. Реални revisions се запазват; частични exports и конфликти се маркират. По-късно видяно поле не наследява availability на по-ранно непълно копие. Групирането на различни source records в incident family остава отделна операция от dedup.

Човешкото потвърждение в §6 е за неясни outcomes и timing, когато автоматичните доказателства не стигат. Основният сбор на logs, traces и event history е автоматизиран. Event-triggered exports трябва да запазват и достъпната предистория; изискванията за normal periods и coverage остават валидни.

Първият Kumo baseline се обучава върху вече наличния mock. Production collection и разширеният trace contract не са предварително условие за този fit.

## 2. Задължителна непрекъсната история

За избраните пилотни приложения пазим тези групи и през спокойните периоди. Всеки ред следва общия temporal envelope от §3.

| Група / предложена таблица | Минимално съдържание | За какво служи |
|---|---|---|
| `entity_identity_history` | Scoped source IDs; canonical customer, app, service, instance, CI и environment; alias mapping; effective interval; версия на разрешаването на идентичност; unresolved status | Свързване на записите без днешното mapping да бъде пренасяно назад |
| `relationship_history` | customer→app, app→service, service→CI, caller→callee; opening/closure revisions и кога са станали известни; relationship type и evidence source | Исторически контекст, shared dependencies и граница на наблюдаваното |
| `service_observation_window` | Service/route/region/version; interval start/end; request/attempt count и failed/slow count с дефиниция; latency histogram или count/sum + отделни quantiles; CPU/memory и приложим saturation сигнал; missingness | Колко работа е изпълнена и как се е изменило поведението. Не осредняваме p95-и, за да получим глобален p95 |
| `change_event_version` | Change ID; service/app/CI scope; announcement, planned/actual times; artifact/config version before/after; rollout scope; state и state publication; pipeline/deployment references | Предварително известни и реално изпълнени промени. Не добавяме финалния outcome към по-ранния execution record |
| `alert_problem_version` | Alert/Davis/problem ID; source detection/open/close times; available version; affected entities; symptom; severity history; rule/config version ако е достъпна | Какво наблюдението е установило и кога; не е автоматично независимо доказателство за клиентско засягане |
| `log_observation` | Stable ID или надежден dedup key; service/instance/CI; event and ingestion times; severity; template/error category; trace/span correlation ако я има; safe message excerpt при нужда | Допълва техническия контекст. Не измисляме correlation IDs за реални records |
| `collection_coverage_window` | Source, entity scope, interval, expected/observed data, heartbeat/export failures, missing intervals, sampling policy, schema/instrumentation version | Разграничава липса на проблем от липса на наблюдение |
| `intervention_event` | Action ID; trigger/decision; targets; planned/executed/verified times; rollback, restart, scale, failover и др.; visible alert/model version; rationale/reference | Отчита кога хората или automation са променили системата |

Request attempts и business transactions са различни знаменатели. Записваме кой броим, дали retries са отделни attempts и коя версия на правилото дефинира failure. Техническо HTTP 200 не гарантира успешна бизнес операция.

**Източници за adapters:** Dynatrace предоставя span analytics и sampling metadata [S5]; Splunk различава event `_time` и indexing `_indextime` [S7]; ServiceNow auditing може да предостави версии на полета [S8]. Точните tenant APIs, permissions, включени полета, latency и retention трябва да се установят на място. Нито една от тези системи сама не гарантира всички редове в предложения договор.

## 3. Общ temporal envelope

Това са канонични lake полета, не твърдение, че всеки vendor ги връща с тези имена.

| Поле | Семантика |
|---|---|
| `collector_instance_id`, `capture_run_id`, `collector_observed_at` | Кой collector е получил конкретното копие и кога; пазят се отделно от canonical source identity |
| `source_system`, `source_tenant`, `source_record_id` | Произход и scoped identity. Еднакво ID в два tenants не е един запис |
| `record_version`, `supersedes_version`, `operation` | Append-only revision; upsert/retract/close. Старото знание се пази |
| `event_time` или `interval_start`, `interval_end` | Кога е станало събитието или приключило измерването |
| `source_recorded_at` | Кога тази версия е записана в източника, ако е доказуемо |
| `first_available_to_predictor_at` | Най-ранният доказан момент, когато тази версия е била достъпна по реалния forecasting път |
| `extracted_at` | Кога е изпълнен конкретният export; повторен export не презаписва първата наличност |
| `effective_from`, `effective_to` | Реална валидност на mapping/state, ако е приложимо; revision clock пази кога сме научили границите |
| `schema_version`, `collector_version`, `time_quality` | Формат, collector версия и known/estimated/unknown качество на часовниците |
| `provenance_ref`, `payload_hash` | Откъде идват bytes и как се проверява възпроизводимостта |

Вход към T допуска само достъпните тогава версии и завършилите тогава измервания. Planned change с бъдеща execution дата е допустим чрез вече наличния announcement, без да се добавят бъдещият actual outcome и финалният rollout.

Backfill, изтеглен днес, не получава автоматично historical availability от event_time. Ако такава наличност може да се докаже от audit/ingestion logs, пазим доказателството. Иначе маркираме неизвестна или оценена наличност и ограничаваме твърдението за historical replay.

За съществуващия mock `available_at_ms` е симулираният момент на наличност. `valid_to_known_at_ms` пази знанието за закриване на relation. Новият adapter трябва да запази тези семантики.

**Пример:** impact започва в 12:00, регистриран е в 14:00, customer attribution е потвърдена на следващия ден. Това може да даде положителен label за прогнозата от 11:00 след узряване на labels. Attribution record-ът не е predictive input за 11:00 или 13:00.

## 4. Distributed traces: какво пазим и какво не заключаваме от тях

OTel моделът определя trace/span identity, parent, links, timestamps, kind, status, resource и instrumentation scope [S3]. За нашето lake представяне на span и околния capture metadata изискваме:

| Полета | Причина |
|---|---|
| `trace_id`, `span_id`, `parent_span_id`, `links` | Възстановяване на синхронни и асинхронни пътища; span ID сам по себе си не е глобален ключ |
| canonical `service_id`, service/instance name, app/CI links, environment/region | Свързване към customer context; неизвестно съответствие остава unknown |
| operation name/route template, span kind | Сравними операции, без персонални IDs в route names |
| start/end, duration, first availability | Времево позициониране и допустимост към T |
| span status, protocol result code, error type, retry/timeout indicators | Разграничаване на техническите резултати; unset status не означава потвърден customer success [S4] |
| deployed version / config reference, instrumentation version | Контекст на промяната и наблюдението |
| sampling stage, rule/version, retention rule, inclusion probability когато е известна | Как примерът е попаднал в набора; неизвестна probability не се заменя с 1 |
| aggregation count, applied read-sampling ratio, dropped/export failure counters когато ги има | Корекция и граници на представителността |
| trace completeness / unresolved parent / missing services status | Непълен trace не се представя като пълна dependency карта |

Tenant/customer key добавяме само когато има доверена source attribution или версиониран mapping. Tokenized business key е достатъчен за joins; request payloads, access tokens и произволни клиентски headers не са необходими training inputs.

### Sampling policy

Пазим отделно: (a) outcome-independent probability sample на обичайния трафик със стратификация при нужда; (b) допълнителни error/slow/new-deployment exemplars; (c) независими request/error totals и coverage. Те могат да имат различен обем и retention, но selection provenance остава наличен. OTel описва head и tail decisions, включително error/latency-based selection [S9].

Не оценяваме population error rate като errors/всички запазени spans в error-enriched sample. Span count не е request count; trace може да има много spans, а retries и aggregation променят броя. Използването на sampling weights изисква известен и приложим sampling design.

В Dynatrace Grail read sampling е per-span, а не trace-aligned. За избран trace exemplar изтегляме всички **налични** spans без допълнително read sampling (`samplingRatio:1`), в подходящ времеви scope и със запазени ограничения/статус на заявката. Това не възстановява spans, загубени при ingest, export или retention. Пазим `sampling.threshold`, `aggregation.count`, `dt.system.sampling_ratio`, когато са достъпни [S5]. Root без parent е нормален; липсващ посочен parent доказва фрагмент, но наличието на всички видими parents не доказва пълнота.

За първия Kumo fit можем да използваме service/route/dependency window aggregates плюс нормализирани event tables. Raw spans са запазените подробни доказателства и източник за следващ controlled experiment. Не е предварително решено, че всеки span трябва да стане graph node.

## 5. Какво запазваме при отваряне на инцидент

Collector-ът създава версиониран evidence manifest, който сочи към immutable exports или immutable dataset partitions. Dashboard links сами не запазват данните.

1. Записва trigger time, incident/problem IDs и **първоначално известния** scope.
2. Pin/export на съществуващата предистория за засегнатите и непосредствените shared dependencies; записва кои sources/интервали са успешно запазени.
3. Продължава да събира през mitigation/recovery и следващия проверочен период. При разширяване на scope добавя нова manifest revision и backfill, доколкото данните още съществуват.
4. Съхранява същия тип data за предварително избрани random calendar windows, benign anomalies и успешни changes. Selection probability/правило се пазят. Matched controls са допълнение за analysis; population validation остава calendar-based.
5. При recovery/adjudication добавя outcomes и revisions в label/evidence слоя, без да ги появява по-рано в predictive graph.

`capture_reason`, incident packet membership, final root cause и списъкът на окончателно засегнатите клиенти не са автоматични predictive features. Те могат да издадат отбора на положителните случаи.

### Колко назад трябва да стига buffer-ът

Нека H е prediction horizon, B — най-големият lookback на подробните данни, D — допустимото закъснение от onset до trigger, E — закъснението на export job. За да възстановим и ранните anchors преди onset, необходимият подробен rolling buffer е поне:

**R ≥ H + B + D + E**, плюс резерв за clock/оперативна несигурност.

Пример за планиране: H=24h, B=7 дни, D=48h, E=6h ⇒ 246h, или 10 дни и 6 часа, преди резерва. Пилотен 14-дневен buffer би покрил тези допускания. Ако D или B са по-големи, 14 дни не са гаранция. За отделна 90-дневна incident-history feature пазим дългосрочната event history; не е необходимо 90 дни сурови spans за тази feature.

Първоначалният export може да е anchored на detection, защото истинският onset още е неизвестен. След adjudication проверяваме дали нужният pre-onset период действително е наличен. При липса записваме gap, не синтезираме enterprise evidence.

Dynatrace документира за Grail traces default retention 10 дни и конфигурируемо съхранение; OpenPipeline може да извлича metrics/alerts и да пропуска span storage [S6]. Това е продуктова възможност, не проверка на нашия tenant. Capture design трябва да провери реалната политика преди първия инцидент.

## 6. Какво допълва човекът

Автоматиката подготвя timeline, IDs и кандидати. Incident owner или service owner потвърждава кратък структуриран запис:

1. **Какво действително е било засегнато?** Customer/app/journey; confirmed, suspected, disproved или unknown. Exposure по topology се пази отделно от observed impact.
2. **Кога е започнало и приключило засягането?** Exact time или earliest/latest bounds, precision и evidence. Ticket created/resolved times се пазят отделно.
3. **С какво го знаем?** Transaction/SLO/support/customer evidence reference и кога това доказателство е станало налично.
4. **Кои записи са един общ инцидент?** Family/dedup links; unresolved връзките остават видими. Един incident може да засяга много клиенти; един customer window може да има няколко families.
5. **Какво действие е предприето и кога е проверено възстановяването?** Потвърждаване/корекция на automated action timeline; отделно мнение за причина и ефективност.

Root cause може да остане unknown. За label „наблюдаван customer impact“ не е нужно да е завършено пълното RCA. Последващи уточнения се добавят като revisions с автор/източник и availability, без пренаписване на миналото.

Не превръщаме mitigation, след която няма impact, в положителен label „предотвратен инцидент“. Записваме действието и наблюдавания резултат. Твърдението, че действието е предотвратило инцидент, е отделна causal хипотеза.

## 7. Labels, coverage и обучение

Единицата е customer×anchor time. Нова observed impact onset в (T,T+24h] дава positive. Оngoing impact, започнал точно в T или преди него, не е нов onset за този target. Същият клиент може да има друг, отделен нов impact в прозореца; ongoing не прави customer label автоматично отрицателен. Избираме production population policy по наличното тогава знание; retrospective ongoing status не се внася скрито като oracle filter.

Пазим отделни `outcome_state` и `coverage_state`. Минимални outcome states: positive_observed, negative_matured, pending, unknown_or_censored. Label maturity идва от reporting/adjudication watermarks и документирана политика. Синтетичният 72h maximum lag не е автоматично валиден за enterprise. Следим late revisions и negative→positive flips. При train/calibration прилагаме еднакъв maturity cutoff за цели anchor cohorts независимо от label sign; не включваме рано известните positives, докато negatives още са pending. Липсващ input и неизвестен outcome се отчитат отделно: непълната телеметрия не обезсилва независимо потвърден impact.

Negative_matured означава: няма регистриран квалифициращ onset в напълно изтеклия прозорец, при достатъчно coverage според target дефиницията и след maturity cutoff. Това не доказва, че никакво неотчетено неудобство не е съществувало. При uncertain onset bounds, които пресичат границата на прозореца, не избираме произволен midpoint; mark/censor или отделна sensitivity analysis.

Final impact evidence определя target-а, но не влиза в predictor преди наличността си. Историята на по-ранни известни инциденти може да има отделна time-gated predictive projection. Labels, ground truth, packet metadata и postmortems са отделени от model feature allowlist.

Chronological train/validation/test, maturation и horizon purges остават задължителни. Shared incident families се отчитат и при splitting, и при uncertainty/incident-level metrics. Пазим all-calendar denominator; evaluation само върху incident packets и красиво подбрани controls не измерва production precision.

## 8. Acceptance criteria за пилота

| Проверка | Какво трябва да е доказуемо |
|---|---|
| Identity | Source record се свързва с canonical entity или има explicit unresolved status; версията на mapping е възстановима |
| Historical replay | За ordinary day, incident day и late-correction case възстановяваме точните достъпни към T inputs |
| Future isolation | Добавяне на по-късна attribution/RCA/mapping correction не променя inputs към по-ранен T; fitted preprocessing/statistics не използват бъдещите cohorts |
| Maturity | Pending и липсващи observations не стават автоматично отрицателни labels |
| Coverage | Всеки оценен интервал има source/collection coverage, включително gaps |
| Sampling | Normal и enriched samples са разграничени; независимите traffic denominators са запазени |
| Family handling | Shared outage не се брои като независима история за всеки засегнат customer |
| Recovery | Export може да се отвори след source retention; bytes/manifest revisions са проверими |
| Reconciliation | Source incidents/changes се сверяват срещу запазените records; дубликати и пропуски се отчитат |

В отчета за data readiness показваме percentages за join coverage, full-window coverage, confirmed customer attribution, timing uncertainty, export success, reporting/ingestion lag, late label flips и независими incident families. Не измисляме универсален pass процент. За всеки model run фиксираме admissible slices и правилата за exclusion, преди да видим резултатите.

## 9. Начална пилотна конфигурация — предложения, не гаранции

- Един ограничен application stack с реални customer mappings и поне една shared dependency.
- Service/route telemetry windows на 1–5 минути, според наличните източници; запазени original intervals и semantics.
- Подробен rolling buffer: 14 дни при допусканията в §5; sampling rate се определя според трафика и нужната coverage, не глобално фиксиран процент.
- Нормализирани observations, histories, outcomes и избрани incident/control exports: първоначално 6 месеца за планиране на cost, с review според броя независими incidents и drift. Това не е обещание за достатъчна sample size.
- Post-recovery capture: начално 24h за проверка на възстановяването; продължаващ incident не се прекъсва по този срок.
- На всяка prediction се пазят model/config/schema version, T, input snapshot manifest, score, threshold/policy version и наличните explanations. Score log-ът е decision evidence, не incident label.

Първо измерваме обема и gaps на пилота, после разширяваме. Не е необходимо всички raw traces да се подават в Kumo или да се пазят завинаги.

## 10. Какво променяме в mock-а и как доказваме смисъла

Виж `KUMO_CAPTURE_LOCAL_ADDENDUM.md` за проверените липси и конкретни seed cases. Новите таблици/fixtures са отделен Kumo supplement. Released dataset, HGB model и старият UI не се променят.

Изпълняваме контролирано сравнение на Kumo конфигурации при едни и същи labels, anchors, splits и budget: (A) entities/mappings/metrics/changes и общото baseline telemetry coverage; (B) A плюс известна past-incident history; (C0) B плюс trace sampling/coverage metadata като входове; (C) C0 плюс trace-derived service/route/dependency observations; (D) C плюс допълнителни log signals, ако са налични. B–A проверява приноса на incident history, C–C0 — приноса на trace съдържанието отвъд неговото покритие. Coverage и provenance се събират за всички arms; променя се само изричният feature allowlist. Всички arms използват коректните clocks. Repeated seeds и ограниченията на tuning се описват. Не оптимизираме генератора, за да произведе по-красив Kumo резултат.

Сравняваме PR performance, precision при фиксиран operational alert budget, incident-level recall, реален lead time спрямо onset, calibration на приложимата честота и processing/training cost. Допълнителен източник се оправдава с измерен marginal value или конкретна нужда за достоверни labels/replay; synthetic ablation не е production ROI.

## 11. Аргументът за enterprise

Изискването е да пазим машинно свързана и исторически коректна оперативна история. Тя позволява да измерим ранните сигнали преди customer impact, да проверяваме прогнозите и да повтаряме анализа след изтичане на source retention. Човекът потвърждава клиентското засягане и времевите граници; collector-ът върши export и joins. Това подпомага и текущите RCA/change reviews, докато проверяваме predictive стойността на Kumo.

Кратка английска версия за предложение към екипите е в `ENTERPRISE_INCIDENT_CAPTURE_BRIEF_EN.md`. Документът не е изпращан и не променя enterprise системи.

## Източници и проверка

Проверени на 2026-12-05. Списъкът подкрепя vendor capabilities; конкретният договор и пилотните параметри са наши предложения.

- [S1 — NVIDIA Kumo: Predictive Queries, Anchor Time, Avoid Data Leakage](https://docs.nvidia.com/sdgm/kumo-engine/user-code-guide/train-a-model/predictive-queries)
- [S2 — NVIDIA Kumo: Generate or Supply Training Tables](https://docs.nvidia.com/sdgm/kumo-engine/user-code-guide/train-a-model/training-tables)
- [S3 — OpenTelemetry: Traces Data Model](https://opentelemetry.io/docs/specs/otel/trace/data-model/)
- [S4 — OpenTelemetry: HTTP span semantics](https://opentelemetry.io/docs/specs/semconv/http/http-spans/)
- [S5 — Dynatrace: Advanced Tracing Analytics, Sampling/aggregation/extrapolation](https://docs.dynatrace.com/docs/observe/application-observability/distributed-tracing/advanced-tracing-analytics)
- [S6 — Dynatrace: Distributed Tracing storage and retention](https://docs.dynatrace.com/docs/observe/application-observability/distributed-tracing/storage)
- [S7 — Splunk Enterprise: default fields, _time and _indextime](https://help.splunk.com/en/splunk-enterprise/manage-knowledge-objects/knowledge-management-manual/9.2/fields-and-field-extractions/use-default-fields)
- [S8 — ServiceNow: Exploring Auditing](https://www.servicenow.com/docs/r/platform-security/exploring-auditing.html)
- [S9 — OpenTelemetry: Sampling](https://opentelemetry.io/docs/concepts/sampling/)

Локални опори: `CONTRACT.md`; `docs/DATA_DICTIONARY.md`; `docs/source_formats.md`; `docs/EVALUATION.md`; `src/incident_synth/{events,formats,telemetry,topology}.py`. Kumo source commit: `3f8dcf3765c8d5b399d6609d5da1eb05cdb785f4`; `TrainingTable.from_source_table`, `Trainer.fit` и `PredictiveQuery.generate_training_table` са проверените API опори. Това е source verification, не проведено обучение.
