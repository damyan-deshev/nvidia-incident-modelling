# Започни оттук — Kumo handoff, ревизия 3

5 декември 2026 г. Този пакет обединява актуалния контекст. Няма нужда да възстановяваш посоката от старите отделни handoff-и. По-късните изрични инструкции на Дамян имат предимство.

## Целта

Изследваме NVIDIA Kumo Engine за нов observed customer impact през следващите 24 часа. **Първо реален Kumo baseline върху наличните mock данни.** Mock-нати са данните; обучението, predictions и оценката трябва да са действителни. HGB опитът е приключен и замразен. Еднотабличният Kumo adapter е само runtime diagnostic, не завършен релационен експеримент.

След първия работещ Kumo fit/predict и replay проверяваме приноса на incident history, trace coverage и trace съдържание при съгласувани labels, cutoffs и splits. Не чакаме production collection или всички допълнителни fixtures, за да започнем. Kumo fit/predict и новите trace fixtures още не са изпълнени в този чат.

## Реалните данни по-късно

Дамян ще организира автоматизирано събиране със scheduled tasks в Codex на шест лаптопа — петима колеги плюс него — при събития от достъпните за всеки системи, с последваща дедупликация. Това е контекст, не задача да изграждаш scheduler, да настройваш лаптопи или да организираш ръчен research. В данните пази source identity/version, collector receipts, availability и coverage. Дубликатите се обединяват; корекциите остават версии.

## Прочети

1. `INCIDENT_RISK_LOCAL_HANDOFF_BG.md` — целият контекст, провереното, кодовите опори и scope.
2. `capture_contract/KUMO_CAPTURE_LOCAL_ADDENDUM.md` — следващите mock additions и конкретните seed cases.
3. `capture_contract/INCIDENT_TRAINING_CAPTURE_CONTRACT_BG.md` — data/temporal contract за mock и enterprise; `incident_capture_requirements.json` е машинният вариант.
4. `INCIDENT_RISK_ARTIFACTS.json` — файлове, размери, hashes и статус на предишните доставки.

`capture_contract/ENTERPRISE_INCIDENT_CAPTURE_BRIEF_EN.md` е подготвен английски аргумент към екипите, не изпратено съобщение.

Архивът съдържа документи. Големият dataset, кодът и Kumo source са в вече предоставените пакети. Намери реалните им локални пътища, използвай техническата си преценка и продължи към проверим Kumo резултат. Не е необходимо той да възпроизвежда HGB процентите или alert-а.
