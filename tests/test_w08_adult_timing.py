# tests/test_w08_adult_timing.py
"""Exact adult readiness time statistics, independent of settlement and failed cycles."""
import unittest
from copy import deepcopy

from services.simulation_clock import EventClock
from services.simulation_collection import CollectionRunner, _duration_days
from services.simulation_egg import EggConfig, SPECIES
from services.simulation_growth import GrowthPhase
from services.simulation_lifecycle import LifecycleConfig, ITEMS
from services.simulation_matrix import MatrixRequest, run_matrix
from services.simulation_run import Scenario, run_scenario
from services.world_simulation import Simulation
from services.simulation_defaults import default_profile


def reported_settings():
    d = default_profile(version=2)['overrides']
    egg = d.pop('egg')
    weights = egg.pop('weights')
    d['growth'].update(phase_days=[14, 10, 7, 5, 5, 4],
        phase_decay_rates=[3, 2.25, 1.75, 1.5, 1, .75], initial_energy=85,
        growth_required_energy=70, low_energy_threshold=30, matched_recovery=20,
        food_water_recovery=9, other_recovery=4.5, care_cooldown_hours=5, choice_interval_hours=5)
    d['mystery']['activity_reward_tokens'] = 2
    settings = {**d, 'egg': {'settings': egg, 'weights': [
        {'species_key': k, **v} for k, v in weights.items()]},
        'mystery': {'settings': d['mystery']}, 'xp': {}, 'journey': {}}
    products = [dict(care_item_key=item, token_price=1, category='care', is_enabled=True)
                for item in ITEMS.values() if item]
    return settings, products


def make_runner(*, decay=.0001, purchase=False):
    sim = Simulation(1, 42)
    sim.users[0].tokens = 100
    egg = EggConfig(10, 5, 100, .5, 2,
                    tuple((s, 1, True) for s in sorted(SPECIES)))
    phase = GrowthPhase.from_settings(1, decay, 20, 9, 4.5)
    config = LifecycleConfig((phase,) * 6, 100, 70, 30, 5, 5)
    runner = CollectionRunner(EventClock(sim), egg, config, 2, 3,
                              free_first=True, purchase=purchase)
    runner.clock.schedule(8, 0)
    return runner


class AdultTimingTests(unittest.TestCase):
    def test_ready_not_settled_is_counted_at_exact_check(self):
        runner = make_runner()
        runner.advance(154)  # acquired at 8, hatched at 10, ready at 154
        row = runner.adult_timing()
        self.assertEqual(row['sample_count'], 1)
        self.assertEqual(runner.states[0].settlements, 0)
        self.assertEqual(row['egg_to_adult_days']['mean'], 146 / 24)
        self.assertEqual(row['post_hatch_days']['mean'], 6)
        self.assertEqual(row['extra_growth_days']['max'], 0)
        runner.advance(20)
        self.assertEqual(runner.states[0].settlements, 1)
        self.assertEqual(runner.adult_timing(), row)

    def test_delayed_readiness_counts_actual_extra_time(self):
        runner = make_runner()
        runner.advance(10)
        runner.states[0].life.energy = 60
        runner.advance(24)  # growth check at 34 is rejected
        self.assertEqual(runner.phase_retries[1], 1)
        runner.states[0].life.energy = 100
        runner.advance(200)  # retry at 48, then five 24-hour phases
        row = runner.adult_timing()
        self.assertEqual(row['sample_count'], 1)
        self.assertAlmostEqual(row['post_hatch_days']['mean'], 158 / 24)
        self.assertEqual(row['extra_growth_days']['mean'], 14 / 24)
        self.assertAlmostEqual(row['egg_to_adult_days']['mean'], 160 / 24)

    def test_failed_and_pending_are_excluded(self):
        pending = make_runner()
        pending.advance(120)
        failed = make_runner(decay=10)
        failed.advance(120)
        self.assertEqual(failed.states[0].failures, 1)
        for runner in (pending, failed):
            row = runner.adult_timing()
            self.assertEqual(row['sample_count'], 0)
            for key in ('egg_to_adult_days', 'post_hatch_days', 'extra_growth_days'):
                self.assertTrue(all(value is None for value in row[key].values()))

    def test_multiple_lifecycles_record_individually(self):
        runner = make_runner(purchase=True)
        runner.advance(160)
        runner.clock.schedule(168, 0)
        runner.advance(200)
        self.assertEqual(runner.states[0].settlements, 2)
        self.assertEqual(runner.phase_completed[6], 2)
        self.assertEqual(runner.adult_timing()['sample_count'], 2)
        self.assertEqual(runner.adult_timing()['post_hatch_days']['mean'], 6)

    def test_statistics_median_and_nearest_rank(self):
        self.assertEqual(_duration_days(range(24, 241, 24)),
                         dict(min=1, mean=5.5, median=5.5, p90=9, max=10))

    def test_matrix_timing_matches_direct_run_and_preserves_ledgers(self):
        settings, products = reported_settings()
        before = deepcopy((settings, products))
        scenario = Scenario(user_count=5, hours=2160, seed=42, profile='regular',
                            adaptive=True, growth_visits=4, care_per_visit=3,
                            care_strategy='growth_goal', initial_points=0,
                            initial_tokens=0, egg_reserve=0, daily_points=60)
        matrix = run_matrix(MatrixRequest(scenario=scenario,
                          point_levels=[60], exchange_rates=[12]), settings, products)
        row = matrix['rows'][0]
        self.assertEqual(row['adult_reached'], 5)
        stats = row['adult_timing']
        self.assertEqual(stats['sample_count'], row['adult_reached'])
        self.assertGreaterEqual(stats['post_hatch_days']['min'], 45)
        self.assertAlmostEqual(stats['egg_to_adult_days']['mean'],
                               stats['post_hatch_days']['mean'] + 2/24)
        self.assertAlmostEqual(stats['extra_growth_days']['mean'],
                               stats['post_hatch_days']['mean'] - 45)
        live = deepcopy(settings)
        live['egg']['settings']['free_claim_enabled'] = True
        live['exchange']['points_per_token'] = 12
        direct = run_scenario(scenario, live, products)
        self.assertEqual(stats, direct['diagnostics']['adult_timing'])
        self.assertTrue(row['token_reconciled'] and row['points_reconciled'])
        self.assertEqual((settings, products), before)


if __name__ == '__main__':
    unittest.main()
