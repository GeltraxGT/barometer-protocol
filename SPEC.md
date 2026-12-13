# Barometer Protocol — Specification

```text
Barometer Protocol                                    Research Toy
Category: Informational (project-local)               2026-12-13

              Pressure-Tendency Forecasting as a Protocol Shape
```

> **Status of this memo.** This document is written in an RFC-like style
> for readability only. It is **not** an IETF RFC, was not reviewed by the
> IETF, the IRTF, or any standards body, and carries no standards status
> of any kind. The words "protocol" and "specification" here describe the
> shape of a research-toy simulation in this repository, nothing more.
> Do not cite this document as a standard.

## Abstract

The Barometer Protocol is a deterministic, seeded simulation of a very
old forecasting idea: a falling barometer ("the falling glass") warns of
a coming storm. The simulation separates a latent regime process that
drives a true load from an observed pressure signal that lags and
noises that truth, then compares forecasting policies that read the
signal in different ways — by its absolute level, by its tendency
(rate of fall), by both, by doing nothing new (persistence), and by an
oracle that peeks at the latent regime. This specification defines the
signal model, the tendency, the lag, the alarm rules, how results are
measured, how the scheme can be abused, and — at length — what it does
not show.

## 1. Introduction

For centuries, the practical weather rule was not "pressure is low" but
"pressure is falling, and falling fast". Absolute pressure varies with
altitude, season, and instrument calibration; tendency is a local,
self-referencing signal. That distinction — level versus derivative —
recurs far beyond weather: in load forecasting, queue pressure, error
budgets, and any system where a cheap proxy signal is supposed to warn
of an expensive event before it arrives.

This project turns that rule into a small, measurable question:

> On identical seeded traces, does tendency beat absolute level as a
> storm warning, what does instrument lag cost, and how often does the
> glass fall for no storm at all?

The simulation is a research toy. Its pressure is synthetic, its
"storm" is a latent regime label, and its "load" is a generated series.
Nothing here forecasts real weather or real load (Section 11).

## 2. Conventions and Terminology

The key words **MUST**, **MUST NOT**, **SHOULD**, and **MAY** in this
document describe requirements on implementations *of this toy* (for
example, that the benchmark MUST NOT fabricate results when the core is
absent). They impose no obligations on anyone else.

- **Step**: one discrete tick of simulated time. All rates are per
  step unless stated otherwise. A step has no fixed real-world duration.
- **Latent regime**: the hidden state of the world at a step, one of
  `calm`, `building`, `storm`, `clearing`. Policies (except the oracle)
  MUST NOT read it.
- **True load**: the generated load series driven by the latent regime.
  This is the thing a forecaster would like to anticipate.
- **Observed pressure**: the synthetic barometer reading, in
  hectopascal-like units. It is a lagged, noisy reflection of the
  latent state, not a measurement of any real atmosphere.
- **Tendency**: the rate of change of observed pressure over a window
  (Section 5). Negative tendency is a falling glass.
- **Storm event**: a maximal run of steps in the `storm` regime, or
  equivalently a load excursion above the scenario's storm definition,
  as recorded by the core. The exact event definition used for a run
  MUST be recoverable from its results (Section 8).
- **Alarm**: a policy's binary warning output at a step.
- **Lead time**: steps between the first alarm of an episode and the
  start of the storm event it precedes. Alarms after onset have lead
  time zero or negative and are detections, not warnings.
- **False alarm**: an alarm episode after which no storm event begins
  within the evaluation horizon.
- **Missed storm**: a storm event with no preceding alarm episode
  inside the evaluation horizon.

## 3. Signal Model

### 3.1 Latent regime process

The world is a regime process over `calm`, `building`, `storm`, and
`clearing`. Regimes persist for multiple steps and transition in a
plausible order (calm may build, building may break into storm, storm
clears, clearing returns to calm), with scenario-specific forcing
(Section 7). The process is driven by a seeded pseudorandom generator:
the same seed MUST reproduce the same trace exactly, so that every
policy is judged on identical weather.

### 3.2 True load

True load is a function of the latent regime plus noise: low and flat
in `calm`, rising in `building`, high in `storm`, decaying in
`clearing`. Load is the ground truth the forecast is scored against.
It is generated, not observed; there is no external dataset.

### 3.3 Observed pressure

Observed pressure is a proxy signal coupled to the latent state:
pressure tends to sit high in `calm`, fall through `building`, bottom
out in `storm`, and recover in `clearing` — subject to two corruptions
that are the point of the exercise:

1. **Lag** (Section 4): the instrument responds slowly.
2. **Noise**: per-step measurement noise, whose scale is a scenario
   parameter (the `noisy` scenario turns it up).

Crucially, the coupling is not perfect. The `false_alarm` scenario
decouples them on purpose: pressure falls and no storm follows. Any
policy that alarms on the fall pays for it there, exactly as a sailor
who reefed for a storm that never came.

A conforming core keeps the three series — regime, load, pressure —
conceptually separate, and policies receive only what their definition
allows (Section 6). If a policy can see the regime, it is the oracle,
and MUST be labelled as such.

## 4. Instrument Lag (Aneroid Lag)

A real aneroid barometer does not jump to the true pressure; its
capsule creeps. The model is a first-order lag: the observed pressure
moves a fixed fraction of the way toward its regime-implied target each
step,

```text
p_obs[t] = p_obs[t-1] + alpha * (p_target[t] - p_obs[t-1]) + noise[t]
```

with `0 < alpha <= 1`. Small `alpha` means a sluggish instrument: the
needle is still falling after the storm has arrived, and still low
after it has cleared. Lag therefore attacks warning lead time from
both ends — late to warn, late to stand down — and it smooths the
tendency signal, which can either denoise it or blunt exactly the
sharp fall the tendency policy is listening for. Which effect wins is
an empirical question for the benchmark, not an assumption of this
specification. The `alpha` used for a run SHOULD be recorded with its
results.

## 5. Tendency

The tendency at step `t` over window `w` is the change in observed
pressure across the window, normalised per step:

```text
tendency[t] = (p_obs[t] - p_obs[t-w]) / w
```

- Tendency is undefined for `t < w`; policies MUST NOT alarm on an
  undefined tendency (warm-up steps are silent, not zero-filled —
  zero-filling would manufacture a fake "steady" reading).
- A **falling glass** is `tendency[t] < 0`; a **rapid fall** is
  `tendency[t]` below a negative threshold chosen by the policy.
- Window choice is a bias–variance trade: short windows react fast and
  chase noise; long windows are stable and late. The window is a
  policy parameter and MUST be reported with results, not hidden.
- Tendency is self-referencing: it needs no altitude correction and no
  calibration constant, which is its historical appeal and the reason
  it might beat an absolute threshold whose "low" must be defined
  against a baseline the instrument may not share.

## 6. Policies and Alarm Rules

Five policies are compared. Each maps the information it is allowed to
see to an alarm (and, where it produces a score, a forecast) at each
step:

1. **Persistence** — the baseline. Tomorrow is like today: forecast
   load stays at its current value, and no new warning is issued.
   Every other policy's skill is measured against this one; beating
   persistence is the minimum bar for claiming the glass says anything.
2. **Absolute-threshold** — alarm when observed pressure falls below a
   fixed level. Simple, and hostage to calibration: shift the baseline
   and it alarms forever or never.
3. **Tendency** — alarm when the tendency (Section 5) falls below a
   negative rate threshold: the falling-glass rule proper.
4. **Combined** — alarm when tendency and absolute level agree (for
   example, falling fast *and* already low). Combination SHOULD cut
   false alarms from harmless falls at high pressure, at some cost in
   lead time; the benchmark measures whether it actually does.
5. **Oracle-regime** — alarms from the latent regime itself. This is
   an upper bound, not a competitor: it prices the information lost to
   lag, noise, and proxy-ness. It MUST be labelled an oracle wherever
   its numbers appear, and MUST NOT be ranked as if it were a policy
   anyone could deploy.

Alarm hygiene rules apply to all non-oracle policies:

- **Hysteresis / cooldown**: once alarmed, a policy SHOULD require the
  signal to recover past a (less strict) reset condition, or a
  cooldown to elapse, before a new alarm episode can start. Without
  this, a signal jittering on a threshold manufactures dozens of
  "episodes" and corrupts false-alarm counting.
- **Episodes, not steps**: detection and false-alarm rates count alarm
  *episodes*, not alarmed steps. A policy that alarms continuously
  has one long episode, not a perfect detection record.
- Thresholds, windows, and cooldowns are parameters. They MUST be
  fixed before a run and recorded with its results; tuning them on the
  same traces used for scoring is gaming (Section 10.3).

## 7. Scenarios

Each scenario is a seeded trace family that stresses a different
failure mode. Policies face identical traces within a scenario.

- **stable** — long calm, little happens. Tests whether a policy can
  stay quiet; any alarm here is nearly pure false alarm.
- **regime_shift** — the baseline itself moves. Absolute thresholds
  calibrated to the old regime misfire; tendency should not care.
- **false_alarm** — pressure falls, no storm follows. The scenario the
  falling-glass rule would rather forget; it prices alarm fatigue.
- **slow_build** — a long, gentle build. Tendency over a short window
  may never look "rapid" even though the destination is a storm.
- **noisy** — measurement noise turned up. Short-window tendency
  chases noise; lag and longer windows earn their keep, or don't.
- **abrupt_storm** — the storm arrives with little build. Lead time is
  structurally near zero; honest policies detect rather than warn.

A result that only reports the scenarios a policy wins is not a result.
Benchmarks MUST report all scenarios run, including losses.

## 8. Measurement

For each policy × scenario, the benchmark reports:

- **Forecast skill** versus persistence — for example Brier score for
  storm probability or RMSE for load, expressed as skill relative to
  the persistence baseline (positive beats persistence, negative loses
  to doing nothing). The scoring rule used MUST be named in the
  results; Brier and RMSE numbers are not interchangeable.
- **Storm detection rate** — fraction of storm events with a preceding
  alarm episode inside the evaluation horizon.
- **False alarm rate** — false alarm episodes per trace (or per step,
  if so labelled; the denominator MUST be stated).
- **Warning lead time** — mean/median steps of lead over detected
  storms. Lead time averaged only over detections flatters policies
  that detect only slow storms, so it MUST be read next to the
  detection rate, never alone.
- **Missed storms** — count (and rate) of events with no warning.

Fairness requirements:

- Identical seeded traces across policies within a scenario. A policy
  MUST NOT get its own weather.
- Seeds, scenario parameters, policy parameters, and the evaluation
  horizon MUST be recorded in the results artefact so a run can be
  reproduced or challenged.
- The oracle's numbers bound the achievable; the gap between the best
  real policy and the oracle is the cost of observing through a lagged,
  noisy proxy, and SHOULD be reported as such.

### 8.1 Benchmark interface (core API expectation)

The benchmark harness (`bench/bench.py`) and the CLI (`bin/barometer`)
discover the simulation core at runtime. The expected core API is:

```python
# barometer/core.py
def run_benchmark() -> dict:
    """Run all scenarios x policies on identical seeded traces.

    Returns a JSON-serialisable dict: seeds and parameters, plus
    per-scenario, per-policy metrics as defined above. Must be
    deterministic for a fixed seed set.
    """
```

- `run_benchmark()` takes no required arguments and returns a plain
  JSON-serialisable `dict` (no custom objects, no NaN/Infinity, which
  are not valid JSON).
- The harness calls it defensively: if the `barometer` package or
  `run_benchmark` is absent, the harness MUST refuse — exit code 2, an
  explanatory message, and **no results file written**. Fabricating,
  stubbing, or recycling stale numbers in the core's absence is the one
  unforgivable sin of a benchmark.
- On success the harness writes the returned dict to
  `bench/results.json` and exits 0. If the core raises, or returns
  something that is not a JSON-serialisable dict, the harness exits 1
  and writes nothing.
- The CLI's `demo` and `sim` commands use the same discovery, trying
  `run_demo` / `demo` / `run_simulation` / `simulate` first if the core
  provides them, and falling back to `run_benchmark`. Absent core:
  exit 2. Unknown command or bad usage: exit 1. Success: exit 0.

## 9. Worked Intuition (Non-Normative)

A slow build under a sluggish instrument: pressure drifts down a
little each step, lag keeps the needle behind the truth, short-window
tendency hovers just above the rapid-fall threshold, and the tendency
policy stays silent until the storm is effectively present — detection
without warning. The absolute policy, meanwhile, crosses its level
earlier precisely because the fall was cumulative. Reverse the
scenario — a regime shift that rebases pressure — and the absolute
policy alarms at the new normal forever while tendency, caring only
about change, stays calm. Neither rule dominates; that is why both are
in the benchmark, and why the combined policy exists. These are
hypotheses the numbers may embarrass.

## 10. Abuse and Failure Modes

### 10.1 Signal spoofing

Whoever controls the pressure signal controls the alarms. In any real
descendant of this scheme — load forecasting from a proxy metric, say —
an actor who can depress the proxy (or inflate it, to suppress a
warning) can manufacture or veto storms. Defences are the usual ones
and none are in this toy: authenticate the sensor, cross-check
independent signals, and treat a single proxy as a hint, never a
trigger for irreversible action.

### 10.2 Alarm fatigue

A policy that cries storm in the `false_alarm` and `stable` scenarios
trains its operator to ignore it, after which its detection rate on
paper is irrelevant. False-alarm rate is therefore a first-class
metric, not a footnote, and a policy SHOULD be judged on the pair
(detection, false alarms) together. Optimising detection alone is how
you get an alarm that is always on.

### 10.3 Gaming the thresholds

Thresholds tuned on the scoring traces, scenarios chosen after seeing
results, seeds shopped until tendency wins — all convert a benchmark
into advertising. Parameters MUST be fixed before scoring, all
scenarios reported, and seeds recorded (Sections 6–8). The oracle
MUST NOT leak into a real policy's inputs; an implementation that
peeks at the regime and calls itself "tendency" is fraud, not tuning.

### 10.4 Proxy collapse

The deepest failure is the proxy stopping meaning what it meant:
pressure falls for reasons unconnected to storms (the `false_alarm`
scenario, made permanent), or storms stop announcing themselves in
pressure at all. No threshold survives that. A deployed descendant
would need ongoing revalidation of the proxy against outcomes; this
toy can only demonstrate the failure in miniature.

## 11. Honest Limits

- This is a **research toy simulation**. The regimes, load, pressure,
  lag, and noise are invented; parameters are chosen to make the
  trade-offs visible, not fitted to any atmosphere or any real load
  series. Results say something about the *shape* of the
  level-versus-tendency question inside this model, and nothing
  directly about weather, capacity planning, or operations.
- The lag model is a single first-order term. Real aneroid lag,
  temperature effects, and diurnal pressure tides are absent; the
  diurnal tide alone would punish naive tendency thresholds in the
  real world.
- Regimes are discrete and few. Real build-ups are continuous and
  multi-causal; a four-state world flatters every policy, especially
  the oracle.
- Skill is measured against persistence inside the same toy. Beating
  persistence here does not imply beating a real forecast baseline
  anywhere else.
- Lead time is in steps of invented duration. It MUST NOT be quoted
  as minutes or hours.
- Small seed counts make rates coarse. Differences within noise are
  not victories, and the README's numbers MUST present losses with the
  same prominence as wins.

## 12. Security Considerations

The simulation itself has no network surface, no credentials, and no
input beyond seeds and parameters; it is Python standard library only.
The relevant security content is Section 10: a warning system built on
a spoofable proxy, tuned to be gamed, or noisy enough to be ignored is
a liability wearing a dashboard. The benchmark's refusal to fabricate
results without a core (Section 8.1) is a small integrity control in
the same spirit.

## 13. IANA Considerations

None. This document requests no registries, code points, or
assignments, consistent with it not being an IETF document.

## Appendix A. Command-Line Interface

```text
bin/barometer demo    Run the core demo/simulation summary, if present.
bin/barometer bench   Run the benchmark; write bench/results.json.
bin/barometer sim     Run one simulation/benchmark pass; print JSON.
bin/barometer --help  Show usage.
```

Exit codes: `0` success (or help), `2` core absent — refused, nothing
fabricated, `1` usage error or core failure. `bench/bench.py` follows
the same convention.

## Appendix B. References (Informative)

- The centuries-old mariner's rule that a rapidly falling glass warns
  of storm — the folk protocol this toy formalises. No specific text
  is cited; the rule is common maritime knowledge.
- `CONTRACT.md` in this repository — the slice contract this
  specification, benchmark harness, and CLI implement (Slice B).
