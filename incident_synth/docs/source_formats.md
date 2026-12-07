# Source formats

The source files contain synthetic observations in two offline exchange formats. Dynatrace-shaped records reproduce selected response fields from the classic Environment API v2. Splunk-shaped records reproduce structured HTTP Event Collector (HEC) envelopes. Both use project-generated identifiers, names, observations and time windows. Vendor certification and replay against a live deployment have not been tested.

## File layout and joins

`raw/source_manifest.json` counts source entities, metric points, problem states, and HEC events by index. Counts of metric points include explicit JSON null slots. Each JSONL line is a complete JSON object. Decompress the gzip stream before decoding the lines. File order within each HEC bucket follows event time.

| Path under `raw/` | Unit on disk | Link to normalized records |
| --- | --- | --- |
| `dynatrace/entities/<TYPE>-NNNN.json` | One entity-list page per file, up to 400 entities | SERVICE and HOST IDs match their table keys. APPLICATION entities carry the original `app_id` as a tag. |
| `dynatrace/metrics/day=YYYY-MM-DD/query.jsonl.gz` | Each line contains a query result for a disjoint group of up to 128 services, across all five metrics | Join `data[].dimensionMap["dt.entity.service"]` and `data[].timestamps[i]` to `service_id` and `timestamp_ms` in the same telemetry partition. The adjacent `provenance.json` names the normalized file and availability column. |
| `dynatrace/problems/lifecycle.jsonl.gz` | Each line contains the one-problem response visible at a lifecycle transition | `problemId` is the synthetic `incident_id`. Join the problem ID and status to `problems/availability.json` to obtain the observation's availability. |
| `splunk/<index>/bucket_YYYY-MM-DD/events.jsonl.gz` | One HEC event per line | `fields.synthetic_event_id` identifies the log. Base logs have `fields.telemetry_id` and `fields.service_id`. Audit logs have `fields.change_id` and `fields.service_id`. Each logical bucket contains `manifest.json` with its row count and first/last occurrence in UTC epoch milliseconds. |

### Entities and problems

Entity pages represent one end-of-run configuration snapshot. Visible service tags reflect effective application and host placements whose records were available by the last millisecond of the simulation. A known interval closure ends a relationship. Active service dependencies appear as outgoing `calls` references. Use the normalized relationship histories for earlier states. Backfilling this snapshot into historical features can expose a future host move or service relationship.

Catalog applications are represented as classic APPLICATION entities with a synthetic 16-digit hexadecimal suffix. The `app_id` tag preserves the catalog key. Entity first-seen time comes from the modeled creation time, and last-seen time is the snapshot cutoff. Entity pagination uses local cursor strings. Each `nextPageKey` names the following file stem within the same entity type. Metric responses are independent queries and have null `nextPageKey`.

A mock Davis problem opens when detection becomes available. The response exposes detection time as `startTime`, the reported symptom in `title`, the detecting service in `affectedEntities`, and `endTime = -1`. Its severity category describes the reported symptom. A closed response becomes available at the later of resolution time and the first millisecond after the open record became available. Transitions beyond the observation window are omitted. These are generated observations, with no vendor inference engine or live endpoint. The end-of-run lifecycle archive includes future states relative to earlier cutoffs. Filter its availability records before reconstructing an earlier snapshot.

### Metric semantics

The five custom metric IDs share the prefix `custom:synthetic.service.`. Their names and units match the normalized telemetry columns.

| Suffix | Unit |
| --- | --- |
| `request_count` | Requests in the completed interval |
| `error_rate` | Fraction of requests, from 0 to 1 |
| `latency_p95_ms` | Milliseconds at the 95th percentile |
| `cpu_percent` | Percent utilization |
| `memory_percent` | Percent utilization |

Each point repeats the canonical interval-end timestamp in UTC epoch milliseconds. A day file follows its normalized partition, including its midnight endpoint when present. Existing rows with a missing measurement emit JSON null for that metric. A gap in the underlying rows contributes no timestamp. A metric file represents a complete historical export. For decisions at time `t`, join the point to its source row and require `available_at_ms <= t`.

### Splunk event streams

| Index | Sourcetype | Event body |
| --- | --- | --- |
| `application` | `synthetic:application:json` | JSON request result, log level, status, duration and message |
| `edge` | `synthetic:proxy:access` | Plain-text request path, HTTP status, duration and service identifier |
| `infrastructure` | `synthetic:host:syslog` | Syslog-style host-agent resource sample with CPU or memory percentage |
| `change_audit` | `synthetic:change:audit` | JSON execution record containing change type, risk, rollout fraction and team |

The generator produces exactly `logs_per_day` base events per day, in addition to one execution audit event for each in-window change. Base events sample the day's observed service intervals with replacement. This simulates a sampled log feed with its own configured volume. A record's occurrence falls inside its source interval. The service error rate influences the probability of a failed request, with independent noise. Latency samples scale with the interval's p95. Infrastructure messages report the interval measurement. A missing measurement is explicit in the event body where applicable.

HEC `time` uses seconds with millisecond precision. `fields.synthetic_available_at_ms` uses integer milliseconds. Base events become visible after event transport and after their source measurement is available. The audit timestamp is execution time and its visibility comes from the change record. Log `host` comes from the effective physical service placement at the event time, including moves inside a measurement interval. The emitter identity is observed with the log. The normalized host-mapping record can arrive separately. For a merged chronological replay, merge the timestamp-ordered streams from the indexes. For a point-in-time consumer, enforce the availability cutoff as well.

## Vendor format references

The format definitions below were checked against first-party documentation on 2026-12-04. They supply field names, types, and timestamp conventions. The generator supplies the data.

- A monitored-entity result has an `entities` array, `totalCount`, `pageSize` and `nextPageKey`. An entity has a string `entityId`. Relationship references carry a type and ID. First- and last-seen timestamps use UTC epoch milliseconds. [Dynatrace monitored entities list](https://docs.dynatrace.com/docs/dynatrace-api/environment-api/entity-v2/get-entities-list)
- A metrics query returns `result`, with one `metricId` and a `data` array per metric. Each series identifies its dimensions and pairs each `timestamps[i]` with `values[i]`. The timestamp marks the end of the measurement slot. [Dynatrace metric data points](https://docs.dynatrace.com/docs/dynatrace-api/environment-api/metric-v2/get-data-points)
- A problem list contains a `problems` array. A service in `affectedEntities` uses an `EntityStub` with `entityId.id`, `entityId.type` and an optional `name`. Problem start and end times use UTC epoch milliseconds. Open problems have `endTime = -1`. [Dynatrace problems list](https://docs.dynatrace.com/docs/dynatrace-api/environment-api/problems-v2/problems/get-problems-list)
- An HEC envelope accepts event text or a JSON object in `event`, optional metadata fields such as `source` and `index`, and flat indexed attributes in `fields`. The generator uses seconds since the Unix epoch in `time`. Multiple envelopes can be batched. [Splunk HEC event format](https://help.splunk.com/en/splunk-cloud-platform/get-started/get-data-in/10.8/get-data-with-http-event-collector/format-events-for-http-event-collector)
- Splunk Enterprise indexers construct bucket directories containing a rawdata journal, tsidx files and metadata. The archive's logical buckets hold compressed HEC input and a manifest. A Splunk indexer builds its own physical buckets when it ingests events. [How Splunk stores indexes](https://help.splunk.com/en/splunk-enterprise/administer/manage-indexers-and-indexer-clusters/10.0/manage-index-storage/how-the-indexer-stores-indexes)
