"""Generate fictional service episodes, recorded changes and customer impact evidence."""
from __future__ import annotations

import numpy as np
import pandas as pd


MINUTE = 60_000
HOUR = 60 * MINUTE
DAY = 24 * HOUR
SEVERITIES = np.array(["minor", "major", "critical"])
RISK = np.array(["low", "medium", "high"])

COLUMNS = {
    "changes": "change_id service_id planned_start_ms announced_ms executed_ms available_at_ms change_type risk_class rollout_fraction team",
    "change_outcomes": "change_id outcome recorded_ms",
    "change_episode_links": "change_id episode_id",
    "episodes": "episode_id incident_id service_id scenario precursor_start_ms onset_ms end_ms strength causes_incident",
    "incidents": "incident_id root_service_id onset_ms end_ms detected_ms available_at_ms severity title scenario",
    "customer_impacts": "impact_id incident_id company_id app_id onset_ms end_ms available_at_ms severity",
    "exposures": "incident_id company_id app_id exposed_ms was_impacted",
}


def _frame(name, records):
    result = pd.DataFrame.from_records(records, columns=COLUMNS[name].split())
    for col in result:
        if col.endswith("_ms"):
            result[col] = result[col].astype("int64")
        elif col in ("causes_incident", "was_impacted"):
            result[col] = result[col].astype("bool")
        elif col in ("strength", "rollout_fraction"):
            result[col] = result[col].astype("float32")
        else:
            result[col] = result[col].astype("string")
    return result


def _draw_times(rng, n, start, end, *, working_hours=False, late_factor=1.0, stratified=False):
    """Sample an inhomogeneous process in absolute UTC hours, including partial hours."""
    boundaries = np.arange(start, end, HOUR, dtype=np.int64)
    dates = pd.to_datetime(boundaries, unit="ms", utc=True)
    business = (dates.dayofweek.to_numpy() < 5) & (dates.hour.to_numpy() >= 8) & (dates.hour.to_numpy() < 19)
    weights = np.where(business, 3.8 if working_hours else 1.25, 1.0)
    weights[boundaries >= start + int(0.65 * (end - start))] *= late_factor
    lengths = np.minimum(HOUR, end - boundaries)
    cdf = np.cumsum(weights * lengths)
    u = (np.arange(n) + rng.random(n)) / n if n and stratified else rng.random(n)
    bins = np.searchsorted(cdf, u * cdf[-1], side="right").clip(0, len(cdf) - 1)
    return boundaries[bins] + rng.integers(0, lengths[bins], size=n)


def _history_ends(frame):
    # pandas' nullable Int64 keeps open intervals exact instead of coercing to float.
    return frame["valid_to_ms"].astype("Int64").fillna(np.iinfo(np.int64).max).to_numpy(np.int64)


def _reverse_edges(topology, service_index):
    deps = topology["service_dependencies"].sort_values("dependency_id", kind="stable")
    sources = service_index.get_indexer(deps["source_service_id"])
    targets = service_index.get_indexer(deps["target_service_id"])
    reverse = [[] for _ in service_index]
    for src, dst, start, end in zip(sources, targets, deps["valid_from_ms"], _history_ends(deps)):
        if src < 0 or dst < 0:
            raise ValueError("unrecognized dependency endpoint")
        reverse[dst].append((src, start, end))
    return reverse


def _changes(services, service_index, start, end, rng):
    n = len(services)
    picks = int(rng.poisson(n * (end - start) / DAY * 0.057))
    executed = np.sort(_draw_times(rng, picks, start, end, working_hours=True))
    release_freq = rng.lognormal(0, 0.5, n)
    svc = rng.choice(n, size=picks, p=release_freq / release_freq.sum())
    risk = rng.choice(3, size=picks, p=[0.6, 0.31, 0.09])
    types = rng.choice(["deployment", "configuration", "schema_migration", "infrastructure"], size=picks,
                       p=[0.57, 0.25, 0.10, 0.08])
    rollout = np.clip(rng.beta(1.7, 1.3, picks) + 0.05, 0.04, 1.0)
    planned = np.clip(executed + rng.normal(0, 40 * MINUTE, picks).astype("int64"), start, end - 1)
    announced = np.maximum(start, np.minimum(executed, planned) -
                           rng.uniform(0.2 * HOUR, 65 * HOUR, picks).astype("int64"))
    observed = executed + (rng.lognormal(1.1, 0.9, picks) * MINUTE).astype("int64")
    later = np.where(executed >= start + 0.65 * (end - start), 1.15, 1.0)
    p_fail = (0.014 + risk * 0.016 + 0.023 * rollout + 0.022 * (types == "schema_migration")) * later
    p_rollback = (0.025 + risk * 0.022 + 0.032 * rollout) * later
    u = rng.random(picks)
    outcome = np.select([u < p_fail, u < p_fail + p_rollback], ["failed", "rolled_back"], default="successful")
    # Technical execution success does not preclude a later user-facing regression.
    p_incident = np.select([outcome == "failed", outcome == "rolled_back"], [0.39, 0.18], default=0.0025)
    regression = rng.random(picks) < p_incident * (0.74 + 0.5 * rollout)
    noisy = ~regression & (rng.random(picks) < np.where(outcome == "successful", 0.024, 0.22))
    recorded = executed + (rng.uniform(0.3, 10.0, picks) * HOUR).astype("int64")
    teams = services["team"].to_numpy()
    change_ids = [f"CHG-{i + 1:08d}" for i in range(picks)]
    changes = _frame("changes", zip(change_ids, service_index.to_numpy()[svc], planned, announced, executed, observed,
                                    types, RISK[risk], rollout, teams[svc]))
    episodes = []
    for i in np.flatnonzero(regression | noisy):
        lag = rng.uniform(2.1, 23.0)
        onset = int(executed[i] + lag * HOUR)
        if onset >= end:
            continue
        lead = min(lag, rng.uniform(2.0, 18.0))
        precursor = max(int(executed[i]), onset - int(lead * HOUR))
        scenario = "change_regression" if regression[i] else "benign_spike"
        episodes.append((onset, int(svc[i]), scenario, precursor, float(rollout[i]), int(i)))
    return changes, change_ids, outcome, recorded, episodes


def _background(config, services, reverse, start, end, rng):
    counts = len(services) * (end - start) / DAY
    activity = rng.lognormal(0, 0.55, len(services))
    tail = np.array([len(edges) for edges in reverse])
    backend = services["tier"].to_numpy() == "backend"
    episodes = []
    # A small-run minimum keeps all regimes represented in the 14-day smoke preset.
    for scenario, rate, late in (("capacity", 0.00115, 1.55), ("dependency", 0.00072, 1.05),
                                 ("sudden", 0.00072, 0.95), ("benign_spike", 0.0040, 1.25)):
        n = max(int(np.ceil(config["days"] / 5)), int(rng.poisson(counts * rate)))
        times = _draw_times(rng, n, start, end, late_factor=late, stratified=True)
        weights = activity
        if scenario == "dependency":
            weights = activity * np.where(backend, 1.35, 1.0) * (0.1 + np.minimum(tail, 40))
        service_ids = rng.choice(len(services), size=n, p=weights / weights.sum())
        for svc, t in zip(service_ids, times):
            has_lead = scenario != "sudden" and (scenario != "benign_spike" or rng.random() < 0.88)
            lead = int(rng.uniform(2, 18) * HOUR) if has_lead else 0
            episodes.append((int(t), int(svc), scenario, max(start, int(t) - lead), 1.0, None))
    return episodes


def _propagate(root, onset, end, strength, scenario, reverse, rng):
    """Spread to live callers, attenuating at each hop and sharing a family clock."""
    affected = {root: (onset, strength)}
    frontier = [root]
    for depth in range(2):
        downstream = []
        for parent in frontier:
            parent_time, parent_strength = affected[parent]
            for caller, valid_from, valid_to in reverse[parent]:
                if caller in affected or not valid_from <= parent_time < valid_to:
                    continue
                p = (0.62 if scenario == "dependency" else 0.20) * (0.80 ** depth)
                if rng.random() >= p:
                    continue
                arrival = parent_time + int(rng.uniform(3, 49) * MINUTE)
                if arrival >= min(end, valid_to):
                    continue
                affected[caller] = (arrival, max(0.30, parent_strength * rng.uniform(0.55, 0.92)))
                downstream.append(caller)
        frontier = downstream
    return affected


class _CustomerRoutes:
    def __init__(self, history, rng):
        history = history.sort_values(["app_id", "company_id", "valid_from_ms"], kind="stable").reset_index(drop=True)
        self.groups = history.groupby("app_id", sort=False).indices
        self.companies = history["company_id"].to_numpy(dtype=str)
        self.starts = history["valid_from_ms"].to_numpy(np.int64)
        self.ends = _history_ends(history)
        usage = history["usage_weight"].to_numpy(float)
        self.usage = np.clip(usage / max(float(np.quantile(usage, 0.85)), 1e-6), 0, 1.2) if len(usage) else usage
        self.resilience = history["resilience"].to_numpy(float)
        unique, inverse = np.unique(self.companies, return_inverse=True)
        self.reporting = rng.uniform(0.69, 0.98, len(unique))[inverse]

    def observe(self, incident, app, exposure_time, family_end, strength, family_severity, rollout,
                rng, exposures, impacts):
        indices = self.groups.get(app)
        if indices is None:
            return
        live = indices[(self.starts[indices] <= exposure_time) & (exposure_time < self.ends[indices])]
        if not len(live):
            return
        # For overlapping source intervals, take the latest valid version of a route once.
        if len(live) > 1:
            live = live[np.r_[self.companies[live][:-1] != self.companies[live][1:], True]]
        n = len(live)
        reach = np.clip(0.12 + 0.28 * strength + 0.09 * family_severity, 0.15, 0.95)
        shared = rng.uniform(0.76, 1.16)
        p = reach * shared * (0.28 + 0.72 * rollout) * (0.47 + 0.54 * self.usage[live])
        p *= 1.0 - 0.70 * self.resilience[live]
        degraded = rng.random(n) < np.clip(p, 0.015, 0.94)
        observed = degraded & (rng.random(n) < self.reporting[live])
        exposures.extend((incident, self.companies[row], app, exposure_time, bool(obs))
                         for row, obs in zip(live, observed))
        selected = live[observed]
        if not len(selected):
            return
        # Service recovery and the actual contract end both bound an impact's lifetime.
        max_end = np.minimum(family_end, self.ends[selected])
        span = max_end - exposure_time
        delay = np.minimum((rng.gamma(1.8, 8.0, len(selected)) * MINUTE).astype(np.int64), span // 2)
        onset = exposure_time + delay
        remaining = max_end - onset
        durations = np.maximum(1, (remaining * rng.uniform(0.42, 1, len(selected))).astype(np.int64))
        ended = np.minimum(max_end, onset + durations)
        ordinary = rng.lognormal(np.log(42), 0.85, len(selected)) * MINUTE
        delayed = rng.uniform(12 * HOUR, 72 * HOUR, len(selected))
        lag = np.where(rng.random(len(selected)) < 0.12, delayed, ordinary)
        available = onset + np.clip(lag, MINUTE, 72 * HOUR).astype(np.int64)
        level = np.clip(family_severity + rng.choice([-1, 0, 1], size=len(selected), p=[0.32, 0.62, 0.06]), 0, 2)
        for row, t, e, a, sev in zip(selected, onset, ended, available, level):
            impact_id = f"IMP-{len(impacts) + 1:010d}"
            impacts.append((impact_id, incident, self.companies[row], app, int(t), int(e), int(a), SEVERITIES[sev]))


def generate_events(config: dict, topology: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    start = int(config["start_ms"])
    end = start + int(config["days"]) * DAY
    seeds = [np.random.SeedSequence([int(config["seed"]), 0x45564E54, i]) for i in range(4)]
    releases_rng, background_rng, episode_rng, observation_rng = map(np.random.default_rng, seeds)
    services = topology["services"].sort_values("service_id", kind="stable").reset_index(drop=True).copy()
    teams = topology["applications"].set_index("app_id")["owning_team"]
    services["team"] = services["app_id"].map(teams)
    service_index = pd.Index(services["service_id"])
    service_ids = service_index.to_numpy()
    apps = services["app_id"].to_numpy()
    names = services["service_name"].to_numpy()
    reverse = _reverse_edges(topology, service_index)
    changes, ids, outcomes, recorded, candidates = _changes(services, service_index, start, end, releases_rng)
    candidates += _background(config, services, reverse, start, end, background_rng)
    candidates.sort(key=lambda c: (c[0], c[1], c[2]))
    routes = _CustomerRoutes(topology["customer_app_history"], observation_rng)
    episodes, incidents, exposures, impacts, causal_changes = [], [], [], [], []
    symptom = ["Elevated error rate", "Request latency increase", "Intermittent service disruption",
               "Request failures", "Service degradation"]
    for onset, root, scenario, precursor, rollout, change_i in candidates:
        benign = scenario == "benign_spike"
        # Overlapping distributions permit large false alarms and low-amplitude incidents.
        median = 0.89 if benign else 1.21
        strength = float(np.clip(episode_rng.lognormal(np.log(median), 0.36), 0.35, 2.45))
        duration = (1.7 if benign else 3.5) * episode_rng.lognormal(0, 0.68) * HOUR
        ended = min(end, onset + max(int(0.5 * HOUR), min(int(duration), 26 * HOUR)))
        family = None if benign else f"INC-{len(incidents) + 1:08d}"
        episode_id = f"EP-{len(episodes) + 1:09d}"
        episodes.append((episode_id, family, service_ids[root], scenario, precursor, onset, ended, strength, not benign))
        if change_i is not None:
            causal_changes.append((ids[change_i], episode_id))
        if benign:
            continue
        det = min(ended - 1, onset + int(episode_rng.uniform(2, 66) * MINUTE))
        visible = det + int(episode_rng.lognormal(1.0, 0.85) * MINUTE)
        severity_score = strength + episode_rng.normal(0, 0.38)
        severity = int(np.searchsorted([1.0, 1.63], severity_score))
        title = f"{episode_rng.choice(symptom)} on {names[root]}"
        incidents.append((family, service_ids[root], onset, ended, det, visible, SEVERITIES[severity], title, scenario))
        if change_i is not None and outcomes[change_i] != "successful":
            recorded[change_i] = max(recorded[change_i], ended + int(episode_rng.uniform(5, 65) * MINUTE))
        affected = _propagate(root, onset, ended, strength, scenario, reverse, episode_rng)
        # Each app receives one route cohort even when multiple services participate.
        app_episodes = {}
        for svc, (arrival, amplitude) in affected.items():
            if svc != root:
                lead = int(episode_rng.uniform(0, 24) * MINUTE)
                episodes.append((f"EP-{len(episodes) + 1:09d}", family, service_ids[svc], "dependency",
                                 max(onset, arrival - lead), arrival, ended, amplitude, True))
            app = apps[svc]
            if app not in app_episodes or arrival < app_episodes[app][0]:
                app_episodes[app] = (arrival, amplitude)
        for app, (arrival, amplitude) in app_episodes.items():
            routes.observe(family, app, arrival, ended, amplitude, severity, rollout,
                           observation_rng, exposures, impacts)
    return {"changes": changes, "change_outcomes": _frame("change_outcomes", zip(ids, outcomes, recorded)),
            "change_episode_links": _frame("change_episode_links", causal_changes),
            "episodes": _frame("episodes", episodes), "incidents": _frame("incidents", incidents),
            "customer_impacts": _frame("customer_impacts", impacts), "exposures": _frame("exposures", exposures)}
