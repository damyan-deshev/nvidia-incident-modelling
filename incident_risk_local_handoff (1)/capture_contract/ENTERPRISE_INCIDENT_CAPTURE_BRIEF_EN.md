# Preserve incident evidence so we can learn from it

Proposal for a scoped production pilot • 5 December 2026

We want to test whether our operational history can predict customer impact early enough to act. That requires a record of what we could see before an incident, what changed, and which customers were actually affected. A closed incident ticket and a dashboard link rarely preserve that record on their own.

The pilot will use Kumo Engine to train and evaluate a relational prediction model. Its operational value remains to be demonstrated. The collection work should also make incident reconstruction and change review more reliable.

## Collection approach already planned

Damyan plans automated collection through scheduled Codex tasks on six laptops: his and five colleagues'. Each task will collect evidence from systems available to that user when relevant system events occur. The outputs will be deduplicated afterwards. This describes the planned operating approach; deployment and event integration have not been verified here.

Collection is automated. Human input is limited to resolving uncertainty in customer impact, timing and evidence. Preserve collector provenance and the source record/version so overlapping exports can be merged without losing corrections or pretending that late data was available earlier. Collector setup is outside the present modelling work. The initial Kumo baseline uses existing synthetic data and does not wait for production collection.

## What we need to preserve

For the applications in scope, collect these continuously and retain ordinary periods under the same documented policies as incident periods:

1. **Identity and dependency history:** customer-to-application, application-to-service, service-to-infrastructure and shared service dependencies. Preserve changes and when each mapping became known.
2. **Service behaviour:** request and failure counts, latency distributions, relevant resource saturation, logs and a documented sample of distributed traces. Include telemetry gaps, collection failures and sampling configuration.
3. **Changes and actions:** planned, announced and executed deployments/configuration changes, affected versions and scope, and the timing of rollback, restart, scaling or failover.
4. **Incident and customer-impact history:** source incident IDs, family/dedup links, detection time, confirmed or uncertain impact onset/recovery, affected customer journeys and supporting evidence. Preserve later corrections as new versions.
5. **Availability and provenance:** for every version, retain event time, when the source recorded it where known, and when our forecasting path could first use it. Keep reproducible export manifests.

When an incident opens, an automated collector should pin or export the relevant pre-incident data before it expires, then continue through recovery. As the affected scope changes, it should extend the evidence set and record any gaps. It must also retain ordinary calendar windows, successful changes and benign anomalies for comparison. An incident-only dataset cannot establish the production false-alert rate.

## What the incident owner needs to confirm

The capture should be prefilled from source systems. The owner confirms only what requires operational judgement:

- Which customers, applications or journeys were affected, and which remain uncertain.
- When the impact started and ended, including time bounds when an exact time is unavailable.
- The evidence for that attribution and when it became known.
- Which records describe the same underlying incident.
- Which actions were taken and when recovery was verified.

Root cause may remain unknown. Evidence preservation should not wait for the full postmortem. Exposure through a shared dependency must remain distinct from confirmed customer impact.

## Ownership

| Owner | Responsibility |
|---|---|
| Observability/platform engineering | Continuous capture, sampling/retention configuration, request denominators and collection health |
| Application/service owners | Stable service/version identity, instrumentation and trustworthy customer/journey attribution |
| Incident management | Confirm impact, timing, evidence, family links and later corrections |
| Data/AI engineering | Versioned lake schema, historical joins, source reconciliation, label maturity and leakage controls |

## How we know the pilot is useful

First demonstrate that we can replay what was known at a historical decision time, including ordinary periods and late corrections. Track join coverage, missing windows, preserved evidence, reporting delays and independent incident families.

Then compare Kumo models using the same outcomes and evaluation windows, adding incident history and trace-derived signals in controlled steps. Measure precision at an agreed alert workload, incident recall, warning lead time, calibration and operating cost. Synthetic results establish that the experiment works mechanically; real historical and shadow evaluation establish whether the predictions help operations.

Start with a bounded application stack. Initial retention and collection intervals are engineering settings to validate against traffic, reporting delay and cost; they are not universal Kumo requirements. Detailed traces can be sampled and preserved selectively while compact histories and service observations remain available over the training period.

**Proposed requirement:** Every in-scope incident produces a versioned, machine-readable evidence record linking the pre-incident state, changes and actions to the observed customer impact. The platform preserves the data automatically; the incident owner confirms the outcome.

## Technical basis

Kumo supports temporal labels and explicitly warns against inputs populated after the outcome [NVIDIA documentation](https://docs.nvidia.com/sdgm/kumo-engine/user-code-guide/train-a-model/predictive-queries). OpenTelemetry documents trace/span structure and [head/tail sampling](https://opentelemetry.io/docs/concepts/sampling/). Dynatrace documents [read sampling and aggregation](https://docs.dynatrace.com/docs/observe/application-observability/distributed-tracing/advanced-tracing-analytics) and [configurable storage/retention](https://docs.dynatrace.com/docs/observe/application-observability/distributed-tracing/storage). The pilot must verify the capabilities and settings of our actual tenant.

This is a proposal, not an already deployed standard. The complete field and temporal contract is in `INCIDENT_TRAINING_CAPTURE_CONTRACT_BG.md`.
