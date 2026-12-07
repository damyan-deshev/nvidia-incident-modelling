# How an incident becomes a customer label

The simulation has three sampling units. A change targets one service. An incident family can spread from one service to callers. An observed impact belongs to one company and application. The same family can produce several positive customer labels. Counts of positive labels and independent families answer different questions.

## Changes and stress

A service averages 0.057 changes per day across the fleet. Individual services have different release frequencies, and releases favor weekday working hours in UTC. Risk class, rollout fraction, and change type influence the probability of a failed or rolled-back execution. Each of the three execution outcomes can be followed by a customer-facing regression. A failed operation can also end with healthy service.

A regression starts showing stress at or after execution. Its planned onset is 2.1 to 23 hours after execution. A visible precursor can last up to 18 hours. Private causal links connect the change to its root episode, including benign stress responses. One public change record supplies three clocks. Its announcement makes the plan visible, its execution marks the action, and its availability marks arrival of the execution record. The retrospective outcome has its own recording time.

| Root mechanism | What the simulator draws |
| --- | --- |
| Change regression | Conditional on technical change outcome and rollout, overlapping intensities across low- and high-risk changes |
| Capacity | Gradual warning with a 2–18 hour lead, truncated at the observation boundary |
| Dependency | Gradual warning on an upstream service, with root selection weighted toward services that have callers |
| Sudden | No pre-onset stress ramp at the failed root |
| Benign spike | Transient stress with overlapping amplitude and timing, including false alarms after changes |

Background family counts scale with service-days. The small-run minimum is one draw per five observation days, rounded up, for each background mechanism. The full preset expects about 31,000 changes and roughly two thousand independent incident families. Time sampling uses stratified draws for background candidates and independent draws for releases. At 65% of the observation period, capacity pressure grows and release outcome risk increases modestly. These choices deliberately create a small distribution shift.

Incident durations use a clipped log-normal draw with a 3.5-hour median. Incident and benign strengths have overlapping log-normal distributions. A root can affect callers up to two dependency hops away. Upstream dependency failures spread more often. Each hop delays the arrival and attenuates the strength. Only dependencies valid at departure and arrival carry the disturbance. Descendant episodes retain the root incident ID. When several affected services belong to an application, its earliest arrival determines the customer exposure cohort. Episodes and impact intervals end at the observation boundary when needed.

## Exposure and evidence

A company is exposed when it has an actual active route to an application at the time the incident reaches that application. The route uses the interval from its effective start through its exclusive end. Knowledge about a contract can arrive later. Feature construction uses the topology that was available at prediction time.

Impact probability depends on service disturbance amplitude, family severity, release coverage, application usage, and customer resilience. Customers in the same application share a random disruption factor. A second draw models customer-specific reporting. The published outcome contains only attributed observations. A negative label therefore means that the simulator recorded no qualifying new impact. The hidden exposure table's `was_impacted` field identifies exposure rows with an observed impact. A missing observation can represent an unaffected customer or an unreported degradation.

Customer impact onset follows exposure and ends by service recovery or route expiry. Ordinary attribution delay has a 42-minute distribution median. Twelve percent of observations enter a delayed reporting path with a 12–72 hour lag. Every impact's report arrives within 72 hours of onset, including reports that arrive after the observation period. An incident's public detection time belongs to its lifecycle. Customer attribution and retrospective change outcome have independent arrival times.

## Daily labels

The label writer starts after burn-in, emits one UTC-day anchor per company, and includes only anchors whose full horizon fits in the observation period. A positive row has an observed onset in the interval `(anchor, horizon end]`. A customer already in an impact at the anchor has `eligible=false` even if another impact begins in the horizon. For multiple onsets, the primary family is the earliest, with lexicographic incident ID breaking ties. The positive becomes knowable when the first qualifying attribution arrives. A negative matures 72 hours after the horizon closes.

Train and validation anchors whose horizons reach the next split boundary are purged. If a family has customer onsets on both sides of a boundary, every anchor receiving that family is purged, including cases where another family supplied the primary incident. The report in `reports/labels.json` includes the incremental cost of each purge, eligible prevalence, and counts by split. Benchmark fitting also needs to respect the negative maturity window when simulating what labels were available at a historical training cutoff.
