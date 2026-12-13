import statistics
import unittest

from barometer import (
    HORIZON,
    POLICIES,
    REGIMES,
    SCENARIOS,
    Trace,
    evaluate,
    evaluate_all,
    forecast,
    generate_trace,
    run_all,
    run_scenario,
)


_RUN_CACHE = {}


def mean_brier(policy, seeds=range(8)):
    values = []
    for s in seeds:
        if s not in _RUN_CACHE:
            _RUN_CACHE[s] = run_all(seed=s)
        values.extend(_RUN_CACHE[s][scen][policy].brier for scen in SCENARIOS)
    return statistics.mean(values)


class TraceGeneration(unittest.TestCase):
    def test_deterministic_same_seed(self):
        a = generate_trace("regime_shift", seed=7)
        b = generate_trace("regime_shift", seed=7)
        self.assertEqual(a, b)

    def test_different_seed_differs(self):
        a = generate_trace("noisy", seed=1)
        b = generate_trace("noisy", seed=2)
        self.assertNotEqual(a.pressure, b.pressure)

    def test_all_scenarios_well_formed(self):
        for scen in SCENARIOS:
            tr = generate_trace(scen, seed=3)
            self.assertEqual(tr.steps, 240)
            self.assertTrue(set(tr.regimes) <= set(REGIMES))
            self.assertEqual(len(tr.pressure), len(tr.true_load))
            self.assertTrue(all(950 < p < 1060 for p in tr.pressure))
            self.assertTrue(all(0.0 <= x <= 1.15 for x in tr.true_load))

    def test_custom_steps(self):
        tr = generate_trace("abrupt_storm", seed=0, steps=120)
        self.assertEqual(tr.steps, 120)
        self.assertIn("storm", tr.regimes)

    def test_unknown_scenario_and_short_steps_rejected(self):
        with self.assertRaises(ValueError):
            generate_trace("hurricane")
        with self.assertRaises(ValueError):
            generate_trace("stable", steps=5)

    def test_stable_never_storms(self):
        for seed in range(5):
            tr = generate_trace("stable", seed=seed)
            self.assertNotIn("storm", tr.regimes)
            self.assertEqual(tr.storm_onsets(), ())

    def test_false_alarm_pressure_falls_but_no_storm(self):
        for seed in range(5):
            tr = generate_trace("false_alarm", seed=seed)
            self.assertNotIn("storm", tr.regimes)
            # The glass really does fall into storm territory.
            self.assertLess(min(tr.pressure), 1000.0)

    def test_storm_scenarios_have_storms(self):
        for scen in ("regime_shift", "slow_build", "noisy", "abrupt_storm"):
            tr = generate_trace(scen, seed=0)
            self.assertGreaterEqual(len(tr.storm_onsets()), 1, scen)

    def test_abrupt_has_shorter_building_than_slow_build(self):
        def building_steps(scen):
            return sum(
                generate_trace(scen, seed=s).regimes.count("building")
                for s in range(5)
            )

        self.assertLess(building_steps("abrupt_storm"), building_steps("slow_build"))

    def test_storm_load_exceeds_calm_load(self):
        tr = generate_trace("regime_shift", seed=0)
        storm = [x for r, x in zip(tr.regimes, tr.true_load) if r == "storm"]
        calm = [x for r, x in zip(tr.regimes, tr.true_load) if r == "calm"]
        self.assertGreater(statistics.mean(storm), statistics.mean(calm) + 0.4)

    def test_observed_pressure_lags_true_pressure(self):
        # At storm onset the needle has not yet caught up with the fall:
        # observed pressure sits above true pressure.
        tr = generate_trace("abrupt_storm", seed=0)
        onset = tr.storm_onsets()[0]
        window = range(onset, onset + 4)
        self.assertGreater(
            statistics.mean(tr.pressure[t] for t in window),
            statistics.mean(tr.true_pressure[t] for t in window),
        )


class Policies(unittest.TestCase):
    def synthetic(self, pressure, regimes=None):
        n = len(pressure)
        return Trace(
            scenario="synthetic",
            seed=0,
            regimes=tuple(regimes or ["calm"] * n),
            true_load=tuple([0.3] * n),
            true_pressure=tuple(pressure),
            pressure=tuple(pressure),
        )

    def test_forecasts_are_probabilities(self):
        tr = generate_trace("noisy", seed=0)
        for policy in POLICIES:
            for t in (0, 10, 100, tr.steps - 1):
                p = forecast(policy, tr, t)
                self.assertTrue(0.0 <= p <= 1.0, (policy, t, p))

    def test_unknown_policy_and_bad_t_rejected(self):
        tr = generate_trace("stable", seed=0)
        with self.assertRaises(ValueError):
            forecast("astrology", tr, 0)
        with self.assertRaises(IndexError):
            forecast("absolute", tr, tr.steps)
        with self.assertRaises(ValueError):
            evaluate("astrology", tr)

    def test_absolute_alarms_on_low_pressure_only(self):
        low = self.synthetic([985.0] * 30)
        high = self.synthetic([1025.0] * 30)
        self.assertGreater(forecast("absolute", low, 10), 0.9)
        self.assertLess(forecast("absolute", high, 10), 0.1)

    def test_tendency_alarms_on_fall_not_level(self):
        falling = self.synthetic([1020.0 - 2.0 * i for i in range(30)])
        flat_low = self.synthetic([990.0] * 30)
        # Falling from a high level alarms; flat at a low level does not.
        self.assertGreater(forecast("tendency", falling, 10), 0.9)
        self.assertLess(forecast("tendency", flat_low, 10), 0.5)
        # ...while absolute does the opposite on the flat-low trace.
        self.assertGreater(forecast("absolute", flat_low, 10), 0.9)

    def test_oracle_reads_regime(self):
        tr = self.synthetic(
            [1010.0] * 4, regimes=["calm", "building", "storm", "clearing"]
        )
        probs = [forecast("oracle", tr, t) for t in range(4)]
        self.assertGreater(probs[2], probs[1])
        self.assertGreater(probs[1], probs[3])
        self.assertGreater(probs[3], probs[0])

    def test_persistence_never_extreme(self):
        for level in (960.0, 1025.0):
            tr = self.synthetic([level] * 30)
            p = forecast("persistence", tr, 10)
            self.assertTrue(0.05 < p < 0.9)

    def test_combined_between_absolute_and_tendency(self):
        tr = generate_trace("regime_shift", seed=0)
        for t in range(0, tr.steps, 17):
            lo = min(forecast("absolute", tr, t), forecast("tendency", tr, t))
            hi = max(forecast("absolute", tr, t), forecast("tendency", tr, t))
            self.assertTrue(lo <= forecast("combined", tr, t) <= hi)


class Metrics(unittest.TestCase):
    def test_identical_trace_for_all_policies(self):
        tr = generate_trace("noisy", seed=4)
        before = (tr.pressure, tr.regimes, tr.true_load)
        results = evaluate_all(tr)
        self.assertEqual(set(results), set(POLICIES))
        # Evaluation does not mutate the shared trace.
        self.assertEqual(before, (tr.pressure, tr.regimes, tr.true_load))
        # Same trace regenerated from seed scores identically.
        again = evaluate_all(generate_trace("noisy", seed=4))
        for policy in POLICIES:
            self.assertEqual(results[policy].brier, again[policy].brier)

    def test_metric_bounds_and_counts(self):
        for scen, results in run_all(seed=0).items():
            for policy, m in results.items():
                self.assertEqual(m.scenario, scen)
                self.assertEqual(m.policy, policy)
                self.assertEqual(m.n_forecasts, 240 - HORIZON - 6)
                self.assertTrue(0.0 <= m.brier <= 1.0)
                self.assertAlmostEqual(m.rmse ** 2, m.brier)
                for rate in (m.detection_rate, m.false_alarm_rate):
                    if rate is not None:
                        self.assertTrue(0.0 <= rate <= 1.0)
                if m.lead_time is not None:
                    self.assertTrue(1 <= m.lead_time <= HORIZON)
                self.assertLessEqual(m.missed_storms, m.storm_events)

    def test_persistence_skill_is_zero(self):
        for results in run_all(seed=0).values():
            self.assertEqual(results["persistence"].skill_vs_persistence, 0.0)

    def test_skill_sign_matches_brier_comparison(self):
        for results in run_all(seed=1).values():
            base = results["persistence"].brier
            for policy, m in results.items():
                if policy == "persistence":
                    continue
                self.assertEqual(m.skill_vs_persistence > 0, m.brier < base)

    def test_no_storm_scenario_rates_are_none_not_fabricated(self):
        for scen in ("stable", "false_alarm"):
            for m in run_scenario(scen, seed=0).values():
                self.assertIsNone(m.detection_rate)
                self.assertIsNone(m.lead_time)
                self.assertEqual(m.missed_storms, 0)
                self.assertEqual(m.storm_events, 0)
                self.assertIsNotNone(m.false_alarm_rate)

    def test_false_alarm_policies_actually_false_alarm(self):
        # The scenario must bite: signal policies alarm with no storm.
        results = run_scenario("false_alarm", seed=0)
        self.assertGreater(results["absolute"].false_alarm_rate, 0.1)
        self.assertGreater(results["tendency"].false_alarm_rate, 0.05)

    def test_oracle_best_in_aggregate(self):
        oracle = mean_brier("oracle")
        for policy in POLICIES:
            if policy != "oracle":
                self.assertLess(oracle, mean_brier(policy), policy)

    def test_combined_beats_persistence_in_aggregate(self):
        self.assertLess(mean_brier("combined"), mean_brier("persistence"))

    def test_tendency_leads_absolute_on_regime_shift(self):
        # Tendency warns before onset; absolute mostly reacts after it.
        tend_missed = statistics.mean(
            run_scenario("regime_shift", seed=s)["tendency"].missed_storms
            for s in range(8)
        )
        abs_missed = statistics.mean(
            run_scenario("regime_shift", seed=s)["absolute"].missed_storms
            for s in range(8)
        )
        self.assertLess(tend_missed, abs_missed)

    def test_metrics_to_dict_is_plain(self):
        d = run_scenario("stable", seed=0)["combined"].to_dict()
        self.assertEqual(d["policy"], "combined")
        self.assertIn("skill_vs_persistence", d)
        self.assertIsNone(d["detection_rate"])


if __name__ == "__main__":
    unittest.main()
