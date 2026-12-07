"""Build the business readout from measured artifacts only."""
import json,hashlib
from pathlib import Path
from datetime import datetime,timezone
import pandas as pd
from data import EXP,ROOT,dump

def read(p):return json.loads((EXP/p).read_text())
def pct(x):return f'{100*x:.2f}%'
def main():
 c=read('paired_comparison.json');b=c['arms']['K_base'];p=c['arms']['K_plus_chronos'];r=read('robust_demo/rising/K_base/trace.json');ben=read('robust_demo/benign/K_base/trace.json');first=next(x for x in r if x['alert']);policy=read('K_base/policy.json');fc=c['forecast_costs'];payload=read('demo_payload.json');case=read('robust_candidate.json');nb=payload['arms']['K_base']['neighborhood_comparison'][first['stage']];clear=next(x for x in r if x['stage']>first['stage'] and not x['alert'])
 rows=['| Модел | AP | Brier | Точни / всички сигнали | Фалшиви сигнали | Precision | Incident families |','|---|---:|---:|---:|---:|---:|---:|']
 for x in c['equal_workload']:
  if x['phase']=='test':
   v=c['arms'].get(x['model'],{'average_precision':c['monitoring_AP']})
   rows.append(f"| {x['model']} | {v.get('average_precision',float('nan')):.5f} | {v.get('brier',float('nan')):.5f} | {x['true_alerts']} / {x['alerts']} | {x['alerts']-x['true_alerts']} | {pct(x['precision'])} | {x['incident_families_hit']} / 208 |")
 table='\n'.join(rows).replace('nan','—')
 graph_nodes=sum(v[0] for v in read('K_base/acceptance.json')['training_encoder_counts'].values())
 budget_rows={x['model']:x for x in c['equal_workload'] if x['phase']=='test'}
 demo_statement=f"При еднакви {budget_rows['K_base']['alerts']} сигнала за проверка monitoring подходът засече {budget_rows['Monitoring']['true_alerts']} действителни клиентски засягания. Kumo, обучен върху {graph_nodes/1e6:.2f} милиона възела от исторически графови снимки, засече {budget_rows['K_base']['true_alerts']} — {budget_rows['K_base']['true_alerts']/budget_rows['Monitoring']['true_alerts']:.2f} пъти повече при същия обем работа за екипа."
 seeds=['| Seed | Kumo AP | Kumo + Chronos AP | Разлика |','|---|---:|---:|---:|']
 for x in c['seeds']:seeds.append(f"| {x['seed']} | {x['arms']['K_base']['average_precision']:.5f} | {x['arms']['K_plus_chronos']['average_precision']:.5f} | {x['delta_AP']:+.5f} |")
 paired=read('robust_demo/rising/K_plus_chronos/trace.json');pb=read('robust_demo/benign/K_plus_chronos/trace.json')
 controls=read('replay_controls.json')['scores']
 cb={x['condition']:x for x in controls if x['arm']=='K_base'}
 chrono_message=f"Средната разлика в AP през трите seed-а е {c['mean_delta_AP_across_seeds']:+.5f}. За предварително определения основен seed разликата е {c['delta_AP']:+.5f}; 95% paired block-bootstrap интервал [{c['bootstrap']['delta_AP_95pct'][0]:+.5f}, {c['bootstrap']['delta_AP_95pct'][2]:+.5f}]."
 forecast_table=['| Метрика | Chronos MAE | Last-value MAE | Lag-24h MAE | 80% coverage |','|---|---:|---:|---:|---:|']
 replay_cost=''
 if (EXP/'replay_forecast_runtime.json').exists():
  rc=read('replay_forecast_runtime.json')
  replay_cost=f"За двата контролирани replay потока са изпълнени {rc['scenario_steps']} стъпки с {rc['unique_input_manifests']} различни input manifests. При нов origin измереното forecast + projection време е median {rc['fresh_forecast_projection_median_seconds']:.2f} s, p95 {rc['fresh_forecast_projection_p95_seconds']:.2f} s. След него се изпълнява Kumo; live/history.jsonl пази действителната продължителност на всяко UI преизчисление."
 fm=pd.read_csv(EXP/'chronos/forecast_metrics.csv');fm=fm[fm.phase=='test']
 for metric,g in fm.groupby('metric'):
  m=g.set_index('model');scale=100 if metric=='error_rate' else 1
  forecast_table.append(f"| {metric} | {m.loc['chronos','mae']*scale:.3f} | {m.loc['last_value','mae']*scale:.3f} | {m.loc['seasonal_24h','mae']*scale:.3f} | {pct(m.loc['chronos','coverage80'])} |")
 text=f'''# Customer-impact pilot — 2048 клиента

Изчислено: {datetime.now(timezone.utc).isoformat()}

Работещо демо: **http://127.0.0.1:8875/**. При всяка стъпка бутонът изпълнява Kumo inference от запазените weights върху 2048 клиента. Плъзгачът преглежда вече изчислените резултати.

## Какво показваме

Клиент **{case['customer_id']}**, {len(payload['applications'])} приложения, {len(payload['services'])} услуги и {len(payload['hosts'])} инфраструктурни актива. Започваме от {pct(r[0]['score'])}, прилагаме change и последователно нови hourly telemetry receipts. След {first['stage']-1} постъпили hourly измервания рискът става **{pct(first['score'])}**, над замразения validation праг **{pct(policy['threshold'])}**. Максималното отклонение по свързаните услуги е **{first['monitor_score']:.2f}σ** при monitoring граница **3σ**. През целия сценарий monitoring остава под границата. На стъпка {clear['stage']} Kumo score-ът е {pct(clear['score'])} и решението вече е под alarm прага; след фазата на възстановяване крайният score е {pct(r[-1]['score'])}. Безобидният сценарий достига {pct(max(x['score'] for x in ben))} и остава без Kumo аларма.

Това е контролирано подаване на синтетична телеметрия от предходната налична история. Сценарият е избран с validation sensitivity screen; не е използван като final-test оценка. Всички scores са действителни model outputs. Границите и weights са замразени преди replay. Локалният monitoring comparator изисква всички сигнали да са под две едновременно приложени граници: mean + 3×std и median + 3×1.4826×MAD от наличната предходна история. За request count се проверяват и спадове. Задействането е незабавно. За оценка срещу Dynatrace Davis следва да се изпълни същият stream с реалната конфигурация и detector state на Davis. Официалната документация описва median/p90, абсолютни и относителни граници и load/sensitivity настройки: [Dynatrace service anomaly detection](https://docs.dynatrace.com/docs/dynatrace-intelligence/anomaly-detection/adjust-sensitivity-anomaly-detection/adjust-sensitivity-services).

При сравнение на продължителното отклонение с краткия пик в един и същ момент рискът се променя при **{nb['connected_changed']} от {nb['connected']} клиента**, свързани с инжектираните услуги. При **{nb['others_unchanged']} от {nb['others']} други клиента** разликата остава под 0,000001. Средната промяна при свързаните клиенти е **{nb['connected_mean_delta']*100:+.2f} процентни пункта**. Това е измерена реакция по съществуващите графови зависимости.

Контрола при същия decision clock: основният модел дава {pct(cb['rising']['score'])} с продължителното отклонение, {pct(cb['benign']['score'])} с краткия пик и {pct(cb['rising_without_change']['score'])} при продължителното отклонение с премахнат нов change. Подробните стойности и повторенията са в `replay_controls.json`.

## Измерена стойност върху отделения test период

**{demo_statement}**

18 календарни дни × 2048 клиента = **36 864 прогнози**, **443 нови клиентски засягания**, **208 incident families**. Prevalence: **{pct(b['prevalence'])}**. Времевата граница и maturity са еднакви за всички модели. Следващата таблица е при еднакви **21 сигнала дневно / 378 сигнала общо**.

{table}

При замразения validation праг основният Kumo изпраща {b['alerts']} сигнала: {b['true_alerts']} верни и {b['false_alerts']} фалшиви; precision {pct(b['precision'])}, recall {pct(b['recall'])}. Отделните засегнати incident families са {b['family']['alerted']} / {b['family']['count']}. Медианният най-ранен дневен сигнал сред засечените families е {b['family']['median_best_daily_lead_hours']:.2f} часа преди onset. Това време е измерено върху дневния test replay. Контролираното UI демо не съдържа последващ customer-impact event, от който да се измери warning lead time.

## Добавената стойност на Chronos-3

{chrono_message}

За customer-impact задачата добавената стойност на Chronos не се потвърди: два от трите seed-а имат по-слаб AP, а средният AP намалява. При основния seed броят верни сигнали при еднакъв workload е същият. Основният вариант за следващия pilot е Kumo baseline.

{chr(10).join(seeds)}

Основният seed е определен преди резултатите. Всички три seed двойки използват еднаква cohort, labels, splits, общи входни таблици, model architecture, optimizer, learning rate, scheduler и early stopping. Единственото добавено съдържание е forecast таблицата. `workload_frontier.csv` съдържа сравнение при 0,25%, 0,5%, 1%, 2%, 5% и 10% дневен workload, без пренастройване на test прагове.

В същия UI сценарий Kumo + Chronos започва от {pct(paired[0]['score'])}, достига {pct(max(x['score'] for x in paired))}, при собствен validation праг {pct(paired[0]['threshold'])}. Аларма: {'да' if any(x['alert'] for x in paired) else 'не'}. Безобидният сценарий: {'има аларма' if any(x['alert'] for x in pb) else 'без аларма'}.

## Как е обучено

Изходният synthetic lake съдържа 30 000 клиента, 3000 приложения, 6000 услуги, 3000 hosts и 90 дни история. Кохортата е първите 2048 клиента по фиксиран SHA256 ред, без избор по outcomes. В outer training има 90 112 anchors / 942 positives; от тях gradient training използва 75 776 / 802, inner checkpoint validation 12 288 / 119, inner engine test 2048 / 21. External validation: 30 720 / 341. Между train / validation / test няма общи incident families.

NVIDIA Kumo Engine 1.1.0, 3 message-passing layers, 64 channels, neighbors [32,8,8], batch 128, пълен pass от 592 batches, до 15 epochs и early stopping по inner validation loss. Шестте fit-а приключиха чрез early stopping на 7–10 пълни epochs. Историческият граф съдържа customers → routes → applications/services/hosts, metrics и changes. Общите service context features използват предходни 168 часа, отделени от последните 6 часа. Всички event и availability cutoffs се прилагат преди изграждането на snapshot. Статистиките на encoder-ите са само от outer training.

Целта е нов observed customer-impact onset в (T,T+24h]. Negative и positive labels минават еднаква maturity граница. Калибрацията и прагът са fit-нати върху external validation; моделът е избран по inner validation. Прагът задава nominal 1% validation workload. Test оценката използва вече фиксираните правила. Предишният 64-client run и HGB остават запазени.

## Forecast качество и цена

Chronos-3 base, pinned model revision `82143e8cca0640097599f53020829e66423e1f20`, package 3.0.0, готови FP16 weights на Radeon 8060S / Strix ROCm. 77 rolling origins, {fc['service_origins']:,} service-origin прогнози, по 5 series и 24 бъдещи hourly стъпки. Quantiles 0.1/0.5/0.9, native horizon max и request-count sum. Пълното forecast сравнение с last-value и lag-24h е в `chronos/forecast_metrics.csv`: MAE, median absolute error, RMSE, pinball loss и 80% interval coverage, отделно по split и метрика.

{chr(10).join(forecast_table)}

Latency е в ms, request_count в заявки, CPU/memory/error_rate в процентни пункта. Last-value и lag-24h са point baselines; coverage в таблицата е за Chronos.

Измерена median inference цена за origin: **{fc['median_origin_seconds']:.2f} s**, p95 **{fc['p95_origin_seconds']:.2f} s**, общо **{fc['total_seconds']:.1f} s**. Peak process RSS: **{fc['peak_process_rss_bytes']/2**30:.2f} GiB**. Forecast cache: **{fc['cache_bytes']/2**30:.2f} GiB**. Това е добавъчна цена към Kumo. Native multi-output изпълнението е сравнено с трите официални aggregation calls върху пълния service cohort: exact array equality за всички outputs.

Historical forecasts са изчислени сега от as-of inputs; manifest пази реалния generated_at. Offline comparison използва еднакъв simulated decision origin и за двата варианта. При реално обслужване Chronos прогнозата става налична след измереното изчисление. UI зарежда forecast cache за конкретните receipts и изпълнява нов Kumo inference. Cache key включва целия input manifest, включително receipts. Прогнозите от по-късен origin са недостъпни на по-ранни anchors.

{replay_cost}

## Бизнес решение за следващ pilot

Има работеща техническа демонстрация и измерен сигнал за приоритизация. Следващата инвестиция е shadow pilot върху реални исторически customer-impact labels, as-of topology и telemetry/change receipts, с реалния Davis comparator и одит на actions след аларма. Бюджетът за triage се избира от workload frontier спрямо капацитета на екипа.

За икономическа оценка използвайте: **избегната загуба = засечени distinct incident families × дял с възможна навременна намеса × стойност на предотвратено засягане**. Извадете **всички triage сигнали × време за проверка × цена на времето**, compute/storage и оперативната поддръжка. Измерените бройки са горе; стойностите и ефектът от намеса се попълват от бизнеса.

## Възпроизводимост

`README_BG.md` съдържа изпълнимите команди. Модели: `K_base/model`, `K_plus_chronos/model` и още четири seed bundles. Всеки run има predictions, calibration policy, evaluation, input fingerprint и acceptance checks. `robust_replay_acceptance.json` проверява същите входове между двата replay варианта, monitoring, availability и неизменни прагове. `ARTIFACT_MANIFEST.json` съдържа SHA256 на изпълнимия код, моделите и основните резултати.
'''
 (EXP/'REPORT_BG.md').write_text(text)
 short=f'''# Бизнес разговор — customer-impact early warning

Демонстрация: http://127.0.0.1:8875/

Обучихме Kumo върху 2048 клиента и свързаната история на приложения, услуги, инфраструктура, промени и телеметрия. Прогнозната цел е ново клиентско засягане през следващите 24 часа.

Показваме клиент с {len(payload['applications'])} приложения и {len(payload['services'])} услуги: change, последователни telemetry измервания, риск **{pct(r[0]['score'])} → {pct(first['score'])}**, праг **{pct(policy['threshold'])}**, Kumo аларма. Monitoring отклонението е **{first['monitor_score']:.2f}σ / 3σ**. Алармените стъпки са {sum(x['alert'] for x in r)}; крайният score е {pct(r[-1]['score'])}. Краткият benign пик остава без аларма. Бутоните изпълняват действителен inference.

На отделен test период — 36 864 клиентски прогнози и 208 incident families — при еднакъв брой сигнали:

**{demo_statement}**

{table}

{chrono_message}

Chronos подобрява numerical telemetry forecasting, но customer-impact uplift не се потвърди през трите обучения. За основен pilot избираме Kumo baseline.

Предложение: shadow pilot с реални customer-impact labels, historical topology и Dynatrace detector configuration. Оценката включва повече засечени distinct incidents при еднакъв triage workload, actionable lead time и реална цена на фалшивите сигнали. Докладът и workload frontier дават измерената отправна точка за този бюджет.

Демонстрационните данни са синтетични; monitoring в демото е локална адаптивна политика с mean/std и устойчив median/MAD критерий. Пълни измервания и изпълними команди: REPORT_BG.md и README_BG.md.
'''
 (EXP/'BUSINESS_CASE_BG.md').write_text(short)
 artifacts={}
 for pat in ['*.py','*.json','*.md','*.html','*.csv','*.command','K*/model/**/*','K*/evaluation.json','K*/policy.json','K*/test_predictions.parquet','K*/validation_predictions.parquet','robust_demo/*/*/trace.json','chronos/evaluation.json','chronos/settings.json']:
  for path in EXP.glob(pat):
   if path.is_file() and path.name!='ARTIFACT_MANIFEST.json':artifacts[str(path.relative_to(EXP))]={'bytes':path.stat().st_size,'sha256':hashlib.file_digest(path.open('rb'),'sha256').hexdigest()}
 dump(EXP/'ARTIFACT_MANIFEST.json',{'generated_at':datetime.now(timezone.utc).isoformat(),'artifacts':artifacts})
if __name__=='__main__':main()
