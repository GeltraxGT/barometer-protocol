"""Barometer Protocol core: deterministic seeded pressure-forecast simulation.

Research toy. A latent regime process (calm / building / storm / clearing)
drives a true load; the forecaster only sees an observed pressure signal
that lags the true pressure (aneroid lag) and carries noise. Five policies
forecast, at each step, the probability that a storm regime occurs within
the next ``HORIZON`` steps:

- ``persistence`` -- tomorrow looks like today: load inferred from the
  current observed pressure is assumed to persist.
- ``absolute``    -- alarm on low absolute pressure (the falling glass has
  already fallen).
- ``tendency``    -- alarm on the rate of fall over the last
  ``TENDENCY_WINDOW`` steps, regardless of the absolute level.
- ``combined``    -- tendency + absolute evidence combined.
- ``oracle``      -- knows the current latent regime (upper bound; it does
  not know the future).

All policies are evaluated on the *identical* seeded trace: a trace is
generated once from ``(scenario, seed, steps)`` and every policy reads the
same pressures, regimes and loads. Generation uses only
:class:`random.Random` seeded from a stable CRC of the scenario name plus
the caller's seed, so traces are reproducible across runs and platforms.

Metrics per policy/scenario: Brier score and RMSE of the probabilistic
forecast, skill versus persistence (``1 - brier / brier_persistence``),
forecast-level storm detection rate and false-alarm rate, event-level
missed storms, and mean warning lead time before detected storm onsets.
Rates that are undefined (e.g. detection rate when no storm was forecast
for) are ``None`` rather than a fabricated 0 or 1.
"""

from __future__ import annotations

import math
import random
import zlib
from dataclasses import asdict, dataclass

__all__ = [
    "REGIMES",
    "POLICIES",
    "SCENARIOS",
    "HORIZON",
    "TENDENCY_WINDOW",
    "ALARM_THRESHOLD",
    "Trace",
    "Metrics",
    "generate_trace",
    "simulate",
    "forecast",
    "evaluate",
    "evaluate_all",
    "run_scenario",
    "run_all",
]

REGIMES = ("calm", "building", "storm", "clearing")
POLICIES = ("persistence", "absolute", "tendency", "combined", "oracle")
SCENARIOS = (
    "stable",
    "regime_shift",
    "false_alarm",
    "slow_build",
    "noisy",
    "abrupt_storm",
)

HORIZON = 12           # forecast window: storm within next 12 steps?
TENDENCY_WINDOW = 6    # steps over which the rate of fall is measured
ALARM_THRESHOLD = 0.5  # forecast probability at/above which we alarm
WARMUP = TENDENCY_WINDOW

# True-pressure target (hPa) at the start/end of a regime segment. Building
# falls, clearing rises; storm sits low, calm sits high.
_PRESSURE_TARGET = {
    "calm": (1020.0, 1020.0),
    "building": (1014.0, 1000.0),
    "storm": (988.0, 986.0),
    "clearing": (994.0, 1012.0),
}
# True load driven by the regime (arbitrary units, ~0..1).
_LOAD_BASE = {"calm": 0.25, "building": 0.55, "storm": 0.95, "clearing": 0.40}
# Oracle's regime-conditional storm probability (current regime only).
_ORACLE_P = {"calm": 0.02, "building": 0.65, "storm": 0.97, "clearing": 0.08}

_ABSOLUTE_THRESHOLD = 1003.0   # hPa
_TENDENCY_THRESHOLD = 4.0      # hPa fall over TENDENCY_WINDOW steps

# Scenario definitions: regime segments (regime, nominal duration at
# steps=240), observation noise sigma, aneroid lag factor (fraction of the
# gap to true pressure closed per step), and an extra pressure-target
# offset applied during "building" segments. The false_alarm scenario uses
# a large negative offset: the glass falls hard but no storm ever comes.
_SCENARIO_DEFS = {
    "stable": {
        "segments": [("calm", 240)],
        "noise": 0.8, "lag": 0.35, "building_offset": 0.0,
    },
    "regime_shift": {
        "segments": [("calm", 90), ("building", 18), ("storm", 22),
                     ("clearing", 18), ("building", 16), ("storm", 20),
                     ("clearing", 16), ("calm", 40)],
        "noise": 0.6, "lag": 0.35, "building_offset": 0.0,
    },
    "false_alarm": {
        "segments": [("calm", 40), ("building", 26), ("clearing", 24),
                     ("calm", 50), ("building", 26), ("clearing", 24),
                     ("calm", 50)],
        "noise": 0.6, "lag": 0.35, "building_offset": -16.0,
    },
    "slow_build": {
        "segments": [("calm", 50), ("building", 36), ("storm", 30),
                     ("clearing", 30), ("calm", 94)],
        "noise": 0.5, "lag": 0.30, "building_offset": -6.0,
    },
    "noisy": {
        "segments": [("calm", 30), ("building", 20), ("storm", 24),
                     ("clearing", 20), ("calm", 30), ("building", 20),
                     ("storm", 24), ("clearing", 20), ("calm", 52)],
        "noise": 3.5, "lag": 0.45, "building_offset": 0.0,
    },
    "abrupt_storm": {
        "segments": [("calm", 70), ("building", 4), ("storm", 30),
                     ("clearing", 20), ("calm", 50), ("building", 4),
                     ("storm", 26), ("clearing", 20), ("calm", 16)],
        "noise": 0.6, "lag": 0.35, "building_offset": 0.0,
    },
}
_NOMINAL_STEPS = 240


@dataclass(frozen=True)
class Trace:
    """One seeded simulation trace, shared identically by all policies."""

    scenario: str
    seed: int
    regimes: tuple          # latent regime per step
    true_load: tuple        # load driven by the regime
    true_pressure: tuple    # latent pressure (hPa)
    pressure: tuple         # observed pressure: lagged + noisy

    @property
    def steps(self) -> int:
        return len(self.regimes)

    @property
    def storm(self) -> tuple:
        return tuple(r == "storm" for r in self.regimes)

    def storm_onsets(self) -> tuple:
        """Step indices where a storm regime begins."""
        return tuple(
            t for t, r in enumerate(self.regimes)
            if r == "storm" and (t == 0 or self.regimes[t - 1] != "storm")
        )


@dataclass(frozen=True)
class Metrics:
    policy: str
    scenario: str
    seed: int
    n_forecasts: int
    brier: float
    rmse: float
    skill_vs_persistence: float   # 1 - brier/brier_persistence; 0 for persistence
    detection_rate: float | None  # TP/(TP+FN); None if no storm windows
    false_alarm_rate: float | None  # FP/(FP+TN); None if no calm windows
    lead_time: float | None       # mean steps of warning; None if none detected
    missed_storms: int            # storm onsets with no prior alarm in window
    storm_events: int
    alarms: int

    def to_dict(self) -> dict:
        return asdict(self)


def _rng(scenario: str, seed: int) -> random.Random:
    # Stable across runs/platforms: CRC32 of the name, never hash().
    return random.Random((zlib.crc32(scenario.encode()) << 32) ^ (seed & 0xFFFFFFFF))


def generate_trace(scenario: str, seed: int = 0, steps: int = _NOMINAL_STEPS) -> Trace:
    """Generate the deterministic trace for ``scenario``/``seed``.

    Regime segment durations are jittered by the seeded RNG and scaled to
    ``steps``; the scenario's character (e.g. false_alarm never storms,
    abrupt_storm has almost no building phase) holds for every seed.
    """
    if scenario not in _SCENARIO_DEFS:
        raise ValueError(f"unknown scenario {scenario!r}; choose from {SCENARIOS}")
    if steps < WARMUP + HORIZON + 2:
        raise ValueError(f"steps must be >= {WARMUP + HORIZON + 2}, got {steps}")
    spec = _SCENARIO_DEFS[scenario]
    rng = _rng(scenario, seed)
    scale = steps / _NOMINAL_STEPS

    # Build the latent regime sequence segment by segment.
    regimes: list[str] = []
    targets: list[float] = []
    for regime, nominal in spec["segments"]:
        duration = max(2, round(nominal * scale * rng.uniform(0.85, 1.15)))
        start, end = _PRESSURE_TARGET[regime]
        if regime == "building":
            start += spec["building_offset"]
            end += spec["building_offset"]
        for i in range(duration):
            frac = i / max(1, duration - 1)
            regimes.append(regime)
            targets.append(start + (end - start) * frac)
    regimes = regimes[:steps]
    targets = targets[:steps]
    while len(regimes) < steps:  # jitter shrank the schedule; pad with calm
        regimes.append("calm")
        targets.append(_PRESSURE_TARGET["calm"][0])

    true_pressure, pressure, true_load = [], [], []
    latent = targets[0]
    observed = targets[0]
    for t in range(steps):
        latent += 0.25 * (targets[t] - latent) + rng.gauss(0.0, 0.4)
        # Aneroid lag: the needle closes only part of the gap each step,
        # then observation noise is added on top.
        observed += spec["lag"] * (latent - observed)
        true_pressure.append(latent)
        pressure.append(observed + rng.gauss(0.0, spec["noise"]))
        load = _LOAD_BASE[regimes[t]] + rng.gauss(0.0, 0.05)
        true_load.append(min(1.15, max(0.0, load)))

    return Trace(
        scenario=scenario,
        seed=seed,
        regimes=tuple(regimes),
        true_load=tuple(true_load),
        true_pressure=tuple(true_pressure),
        pressure=tuple(pressure),
    )


simulate = generate_trace


def _logistic(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def forecast(policy: str, trace: Trace, t: int) -> float:
    """Probability (0..1) that a storm occurs in steps t+1 .. t+HORIZON.

    Non-oracle policies read only the observed pressure up to step ``t``;
    the oracle reads only the current latent regime. No policy peeks at
    the future.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; choose from {POLICIES}")
    if not 0 <= t < trace.steps:
        raise IndexError(f"t={t} out of range for {trace.steps} steps")
    p = trace.pressure[t]
    if policy == "oracle":
        return _ORACLE_P[trace.regimes[t]]
    if policy == "persistence":
        # Load inferred from current pressure, assumed to persist; storm
        # if that load sits above the storm-load threshold.
        inferred_load = min(1.15, max(0.0, (1022.0 - p) / 38.0))
        return 0.12 + 0.70 * _logistic((inferred_load - 0.75) / 0.08)
    if policy == "absolute":
        return _logistic((_ABSOLUTE_THRESHOLD - p) / 3.0)
    back = max(0, t - TENDENCY_WINDOW)
    fall = trace.pressure[back] - p  # positive = glass falling
    if policy == "tendency":
        return _logistic((fall - _TENDENCY_THRESHOLD) / 2.0)
    # combined: tendency-led weighted average of the two signals. It is
    # the best non-oracle policy in aggregate, but averaging dilutes the
    # tendency spike in abrupt_storm, so it can miss onsets that pure
    # tendency catches -- an honest tradeoff, measured in the bench.
    absolute_p = _logistic((_ABSOLUTE_THRESHOLD - p) / 3.0)
    tendency_p = _logistic((fall - _TENDENCY_THRESHOLD) / 2.0)
    return 0.4 * absolute_p + 0.6 * tendency_p


def _outcome(trace: Trace, t: int) -> int:
    """1 if a storm regime occurs within the forecast horizon after t."""
    return int(any(r == "storm" for r in trace.regimes[t + 1: t + 1 + HORIZON]))


def evaluate(policy: str, trace: Trace,
             persistence_brier: float | None = None) -> Metrics:
    """Score one policy on one trace."""
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; choose from {POLICIES}")
    last = trace.steps - HORIZON  # forecasts need a full outcome window
    probs, outcomes = [], []
    for t in range(WARMUP, last):
        probs.append(forecast(policy, trace, t))
        outcomes.append(_outcome(trace, t))
    n = len(probs)
    brier = sum((p - y) ** 2 for p, y in zip(probs, outcomes)) / n

    tp = sum(1 for p, y in zip(probs, outcomes) if p >= ALARM_THRESHOLD and y)
    fn = sum(1 for p, y in zip(probs, outcomes) if p < ALARM_THRESHOLD and y)
    fp = sum(1 for p, y in zip(probs, outcomes) if p >= ALARM_THRESHOLD and not y)
    tn = n - tp - fn - fp

    # Event-level view: an onset is detected if any alarm fired in the
    # HORIZON steps before it; lead time is onset minus first such alarm.
    alarm_at = {WARMUP + i for i, p in enumerate(probs)
                if p >= ALARM_THRESHOLD}
    onsets = trace.storm_onsets()
    leads, missed = [], 0
    for onset in onsets:
        prior = [t for t in alarm_at if onset - HORIZON <= t < onset]
        if prior:
            leads.append(onset - min(prior))
        else:
            missed += 1

    if policy == "persistence" or persistence_brier is None:
        skill = 0.0
    elif persistence_brier <= 0:
        skill = 0.0
    else:
        skill = 1.0 - brier / persistence_brier

    return Metrics(
        policy=policy,
        scenario=trace.scenario,
        seed=trace.seed,
        n_forecasts=n,
        brier=brier,
        rmse=math.sqrt(brier),
        skill_vs_persistence=skill,
        detection_rate=(tp / (tp + fn)) if (tp + fn) else None,
        false_alarm_rate=(fp / (fp + tn)) if (fp + tn) else None,
        lead_time=(sum(leads) / len(leads)) if leads else None,
        missed_storms=missed,
        storm_events=len(onsets),
        alarms=tp + fp,
    )


def evaluate_all(trace: Trace) -> dict:
    """Score every policy on the identical trace. Returns {policy: Metrics}."""
    base = evaluate("persistence", trace)
    results = {"persistence": base}
    for policy in POLICIES[1:]:
        results[policy] = evaluate(policy, trace, persistence_brier=base.brier)
    return results


def run_scenario(scenario: str, seed: int = 0,
                 steps: int = _NOMINAL_STEPS) -> dict:
    """Generate one trace and score all policies on it."""
    return evaluate_all(generate_trace(scenario, seed=seed, steps=steps))


def run_all(seed: int = 0, steps: int = _NOMINAL_STEPS) -> dict:
    """Score all policies on all scenarios. Returns {scenario: {policy: Metrics}}."""
    return {s: run_scenario(s, seed=seed, steps=steps) for s in SCENARIOS}


def run_benchmark(seeds=(1, 2, 3, 4, 5)) -> dict:
    """Aggregate metrics over seeds. JSON-serialisable; bench entry point."""
    out = {"seeds": list(seeds), "scenarios": {}}
    for scenario in SCENARIOS:
        per_policy = {}
        runs = [run_scenario(scenario, seed=s) for s in seeds]
        for policy in POLICIES:
            ms = [r[policy] for r in runs]
            def mean(attr):
                vals = [getattr(m, attr) for m in ms if getattr(m, attr) is not None]
                return round(sum(vals) / len(vals), 4) if vals else None
            per_policy[policy] = {
                "brier": mean("brier"), "rmse": mean("rmse"),
                "skill_vs_persistence": mean("skill_vs_persistence"),
                "detection_rate": mean("detection_rate"),
                "false_alarm_rate": mean("false_alarm_rate"),
                "lead_time": mean("lead_time"),
                "missed_storms": mean("missed_storms"),
                "storm_events": mean("storm_events"), "alarms": mean("alarms"),
            }
        out["scenarios"][scenario] = per_policy
    return out


def run_demo() -> str:
    """Small human-readable summary for the CLI demo command."""
    bench = run_benchmark(seeds=(42,))
    lines = ["Barometer Protocol demo (seed 42, Brier score, lower is better)"]
    for scenario, policies in bench["scenarios"].items():
        row = "  ".join(f"{p}={m['brier']:.3f}" for p, m in policies.items())
        lines.append(f"{scenario:15s} {row}")
    return "\n".join(lines)


def run_simulation() -> str:
    return run_demo()
