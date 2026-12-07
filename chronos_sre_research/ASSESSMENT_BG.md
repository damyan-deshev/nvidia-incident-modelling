# Chronos за SRE — наблюдение след промени и прогнозиране на натоварването

Преглед: 6 декември 2026 г. Използвани са официални източници, инсталираният Chronos3.0.0 и завършените pilot резултати. Този документ описва оценка и следващ експеримент; нов regression detector не е изпълняван.

Препоръчваната първа употреба е SRE услуга за фоново наблюдение след deployment и инфраструктурни промени. Екипите on-prem, cloud и storage консумират общ механизъм за прогнози, а всеки екип получава релевантните находки. Входовете се четат от observability средата и наличните change/version събития. Това отразява изрично предпочитанието на Дамян за въвеждане от SRE през собствените му инструменти, независимо от development deployment pipeline-ите.

Основните приложения на Chronos са прогнозиране на търсене и натоварване, ресурсно планиране, прогнози за пикове и сумарен обем, и прогнози с предварително известен контекст. Chronos-3 поддържа multivariate/covariate-informed forecasting, native sum/max/min quantiles и text steering. Amazon дава пример за CPU demand при планирано прехвърляне на трафик между deployments; примерът е симулиран. [Model card](https://huggingface.co/amazon/chronos-3-base), [Amazon Science](https://www.amazon.science/blog/introducing-chronos-3-steering-forecasts-with-natural-language).

За употреба на фамилията в реална организация има публикуван случай с Chronos-2 при Decathlon: demand/replenishment forecasting. Това подкрепя прогнозната употреба, а SRE сценарият се оценява върху собствените ни telemetry данни. [AWS / Decathlon](https://aws.amazon.com/blogs/machine-learning/how-decathlon-runs-demand-forecasting-at-scale-with-chronos-2/).

## Какво измерихме при нас

Synthetic test, hourly telemetry, следващи24стъпки. Сравнението по-долу е с по-ниската test MAE от last-value и lag24h за всяка метрика; това е описателно обобщение на вече завършеното сравнение.

| Метрика | Chronos MAE | По-добър прост baseline MAE | Намаление на MAE |
|---|---:|---:|---:|
| cpu_percent | 2.68861 | 3.77209 | 28.7% |
| error_rate | 0.00121192 | 0.00174189 | 30.4% |
| latency_p95_ms | 14.6104 | 21.0706 | 30.7% |
| memory_percent | 1.64474 | 2.30064 | 28.5% |
| request_count | 134.066 | 184.901 | 27.5% |

Error rate в тази таблица е fraction0–1; CPU/memory са процентни пункта, latency е ms, request_count е брой. Публикуваните80% интервали имат общо80.3–82.8% coverage по метрики. За alerting се проверява и coverage по услуга, режим и хоризонт. Native inference е median32.95s за пълния service cohort на Strix; forecast+projection в replay е median36.59s. Това дава практична отправна точка за периодично фоново изпълнение. Наличните hourly данни позволяват оценка на hourly решения; minute-level detection изисква съответните измервания.

Досегашният Kumo experiment използваше18 обобщени forecast features: native horizon maxima за5metrics и request-count sum, с quantiles0.1/0.5/0.9. Numerical forecasting беше multivariate вътре в една услуга. Cross-service learning, future change covariates и text steering бяха изключени. Запазените per-step forecasts позволяват отделна оценка на forecast residuals и post-change поведение. Customer-impact uplift през трите paired seed-а не се потвърди; това е оценка на конкретния forecast-feature вариант.

## Как работи фоновото SRE наблюдение

1. Непрекъснато се изчисляват и пазят rolling forecasts от наличната към съответния момент telemetry. Това осигурява прогноза отпреди deployment дори когато известието за него пристигне по-късно.
2. Change/version event маркира засегнатите services, hosts и зависимости. Използват се реалните event time и available-at time. Dynatrace поддържа release metadata от environment variables/pod labels и deployment activity events. Консумираме вече наличните източници; покритието се установява от реалната конфигурация. [Dynatrace version detection](https://docs.dynatrace.com/docs/deliver/release-monitoring/version-detection-strategies-latest).
3. За прозореца след промяната се пази фиксирана pre-change reference forecast. Паралелно може да има нова rolling forecast за текущото развитие. Така новите деградирали измервания не заличават веднага сравнението с предходното очакване.
4. Реалната telemetry се сравнява с прогнозната траектория и разпределение. Анализират се размерът на отклонението, общото поведение на latency/errors/load/resources, актуалният traffic mix и промени в capacity/replicas. Където има подходящи непроменени instances или version cohorts, те служат за допълнителен contemporaneous control. Това следва принципа за разграничаване на release population и control; не изисква SRE инструментът да управлява rollout. [Google SRE](https://sre.google/workbook/canarying-releases/).
5. Находката съдържа service/CI, change/version, очаквано и наблюдавано поведение, величина и начало на отклонението, свързани приложения, owner и графики. Тя описва наблюдаваната връзка във времето; причината се установява при разследването.
6. SRE екипът реагира през съществуващите си процедури. Приоритизацията се основава на реални SLO, измерен капацитет и business criticality. Policy се избира по validation false-alert workload и operational cost; quantile crossings сами по себе си не задават paging policy.

## По екипи

| Екип | Какво наблюдава | Полезен изход | Данни за следващата стъпка |
|---|---|---|---|
| On-prem SRE | CPU, memory, service latency/errors; допълнително scheduler, VM pressure, swap, network | Нов ресурсен натиск и деградация по засегнатите hosts/services | Първите5метрики и topology вече съществуват; останалите идват от инфраструктурната telemetry |
| Cloud SRE | Request volume, latency/errors, pod/instance ресурси, throttling, replicas | Неочаквана промяна след rollout; очакван peak и необходим capacity review | Налични traffic/resources; добавят се replicas, quotas, resource requests/limits и scaling events |
| Storage | Read/write latency, IOPS, throughput, queue depth, free bytes, replication lag | Нарастващо I/O натоварване, по-бавно обслужване и прогнозно изчерпване на капацитет | Нужен е storage metrics export; тези специфични series отсъстват от текущите5telemetry targets |

Service-level percentages се използват със своята семантика. За host-level capacity се събира host telemetry; различни service percentages върху един host не се сумират механично. Storage capacity forecasts се сравняват и с проста линейна/seasonal baseline.

## Останалите подходящи приложения

**Capacity planning и предварително подготвяне на ресурси.** Прогнози за traffic, CPU/RAM и native horizon peak. Реалните quotas, load-test капацитет и необходимото време за provision дават decision boundary. За autoscaling се включва историята на replicas/capacity, за да се отчита обратната връзка между добавените ресурси и измерената utilization. Тази употреба има най-силна пряка опора в постигнатата forecast точност.

**SLO/error-budget прогнозиране.** Прогнозирани bad-request и total-request counts позволяват оценка на очакваното потребление на budget. SLO definitions, counters и настоящият остатък са входове. За latency SLO се използват counts/histograms спрямо SLO целта. Hourlyp95 сам по себе си не дава броя заявки над latency целта. Суми/отношения и uncertainty се оценяват съвместно; marginal quantiles не се умножават механично. [Google SRE: alerting on SLOs](https://sre.google/workbook/alerting-on-slos/).

**Планирани traffic migration/failover сценарии.** Бъдещият известен график/traffic split/replica count може да се подаде като covariates. Text steering е отделен вариант за налични change notes. Пазят се baseline и conditioned forecasts с точните assumptions. В pinned3.0.0 API native aggregation с text не се поддържа; този експеримент използва per-step text forecasts и отделна оценка. Официалният translator example използва Bedrock; numerical forecasting вече работи локално. Няма изпълнен text inference в нашия pilot.

## Конкретен следващ experiment

SRE post-change evaluation върху същия synthetic lake, с existing frozen Chronos weights и самостоятелен протокол. Първо се използват запазените origin forecasts там, където cutoff предхожда промяната и още покрива evaluation window. За останалите origins се генерират point-in-time прогнози от наличните receipts. При late-known change се пази реалното време, в което SRE е можел да започне action.

Сравняват се last-value, lag24h, съществуващият monitoring comparator и forecast-residual detector. Включват се benign changes, нормални периоди, day/night demand shifts и overlaps между changes. Правилата се настройват на training/validation, след което се замразяват. Отчитат се false alert episodes на service-day и change, засечени регресии, detection delay, duplicate notifications, owner coverage и compute cost. За сравнение с Davis се записват неговите действителни events и конфигурация.

Регресията след change и бъдещото customer-impact onset са различни labels в този протокол. Synthetic ground truth може да се използва само за оценката; production оценката включва SRE review и реални SLO/incident outcomes. Chronos се оценява първо за полезността на наблюдението. След това residuals, forecast slope и време до реална operational boundary могат да бъдат отделен Kumo input experiment със същите cohorts и времеви договор.

SRE екранът за този pilot показва прогнозната лента отпреди change, наблюдаваната telemetry след него, засегнатите зависимости и екип. Първата бизнес метрика е колко полезни post-change находки получава екипът при същия review workload и колко по-рано ги получава.
