# Barometer Protocol

Pressure forecasting as a protocol shape: the falling glass predicts storms — but is it the **tendency** (rate of fall) or the **absolute** reading that carries the signal, and what do aneroid lag and false alarms cost?

**Live demo:** https://geltraxgt.github.io/barometer-protocol/ · **Spec:** [SPEC.md](SPEC.md) · Research toy simulation, Python stdlib only.

![Demo](docs/screenshots/demo.png)
![Needle falling](docs/screenshots/barometer.gif)

## Design
Latent regimes (calm/building/storm/clearing) drive true load; the instrument sees lagged, noisy pressure. Five policies forecast P(storm within 12 steps) on identical seeded traces: persistence, absolute threshold, tendency, combined, and a labelled oracle-regime upper bound. Six scenarios: stable, regime shift, false alarm, slow build, noisy, abrupt storm.

## Benchmark (real run, `bench/results.json`, seeds 1–5)
Brier score (lower better) / skill vs persistence:

| scenario | persistence | absolute | tendency | combined | oracle |
|---|---:|---:|---:|---:|---:|
| stable | 0.014 | **0.000** | 0.023 | 0.009 | 0.000 |
| regime_shift | 0.162 | 0.188 | 0.103 | **0.096** | 0.039 |
| false_alarm | **0.091** | 0.272 | 0.140 | 0.153 | 0.099 |
| slow_build | 0.079 | 0.087 | 0.137 | **0.075** | 0.050 |
| noisy | 0.162 | 0.181 | 0.189 | **0.127** | 0.056 |
| abrupt_storm | 0.179 | 0.242 | 0.144 | **0.133** | 0.082 |

Honest reading: **combined wins every storm scenario** (skill +0.06…+0.41 vs persistence) and tendency gives the longest honest lead time on regime shift (7.7 steps, missed 0.2 vs absolute 2.0 — absolute reacts after onset). But **every policy loses to persistence in false_alarm**, where the glass falls and no storm comes: absolute skill −2.00, false-alarm rate 0.32. Tendency alone is poor in slow_build (skill −0.73, detection 0.18 — a slow fall never trips the rate threshold) and noisy (−0.17, instrument noise looks like tendency). Combined's averaging dilutes the tendency spike in abrupt_storm (missed 1.8 vs tendency 0.2). The oracle gap (Brier ~0.04–0.08) is the price of not knowing the regime.

## Run
```
./bin/barometer demo
./bin/barometer bench   # writes bench/results.json
python3 -m unittest discover -s tests
```

## Honest limits
Simulation with invented regime/pressure constants; no real weather or load data; pressure is a proxy whose coupling to storms is assumed, not measured — proxy collapse is discussed in SPEC.md. Demo mirrors rules in miniature; bench numbers authoritative. MIT.
