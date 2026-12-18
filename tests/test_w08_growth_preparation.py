# tests/test_w08_growth_preparation.py
"""Regression of the supplied first-tier growth settings and early deadline preparation."""
import unittest
from copy import deepcopy
from bisect import bisect_right
from services.simulation_care_goal import required_energy_until, growth_prepared_energy, PREPARATION_HOURS
from services.simulation_growth import GrowthPhase
from services.simulation_lifecycle import Lifecycle, LifecycleConfig, ITEMS
from services.simulation_defaults import default_profile
from services.simulation_run import Scenario
from services.simulation_matrix import MatrixRequest, run_matrix


def reported_settings():
    d=default_profile(version=2)['overrides']
    egg=d.pop('egg')
    weights=egg.pop('weights')
    d['growth'].update(phase_days=[14,10,7,5,5,4],phase_decay_rates=[3,2.25,1.75,1.5,1,.75],
        initial_energy=85,growth_required_energy=70,low_energy_threshold=30,
        matched_recovery=20,food_water_recovery=9,other_recovery=4.5,
        care_cooldown_hours=5,choice_interval_hours=5)
    d['mystery']['activity_reward_tokens']=2
    settings={**d,'egg':{'settings':egg,'weights':[{'species_key':k,**v} for k,v in weights.items()]},
        'mystery':{'settings':d['mystery']},'xp':{},'journey':{}}
    products=[dict(care_item_key=item,token_price=1,category='care',is_enabled=True)
        for item in ITEMS.values() if item]
    return settings,products


def make_life(hour):
    phases=tuple(GrowthPhase.from_settings(days,decay,20,9,4.5)
                 for days,decay in zip([14,10,7,5,5,4],[3,2.25,1.75,1.5,1,.75]))
    life=Lifecycle(LifecycleConfig(phases,85,70,30,5,5))
    life.hour=hour
    return life


def forecast(life, schedule, end=400, attempts=3, products=None):
    return growth_prepared_energy(life,schedule,bisect_right(schedule,life.hour),end,
        attempts,set(ITEMS.values())-{None} if products is None else products)


class PreparationTests(unittest.TestCase):
    def test_early_preparation_increases_target_before_last_visit(self):
        life=make_life(288)
        schedule=(288,289,296,304,308,312,313,320,328,332,336,337)
        immediate=required_energy_until(life,289)
        self.assertGreater(forecast(life,schedule),immediate)
        self.assertEqual(life.energy,85)
        self.assertEqual(life.cooldowns,{})

    def test_distant_check_uses_immediate_target(self):
        life=make_life(8)
        self.assertGreater(life.next_check-life.hour,PREPARATION_HOURS)
        self.assertEqual(forecast(life,(8,16,20,24)),required_energy_until(life,16))

    def test_no_spending_for_check_beyond_simulation_cutoff(self):
        life=make_life(288)
        self.assertEqual(forecast(life,(288,289,296,304,308,312),end=312),
                         required_energy_until(life,289))

    def test_check_at_same_hour_runs_before_care(self):
        life=make_life(332)
        self.assertEqual(forecast(life,(332,336,337)),82)
        self.assertEqual(required_energy_until(life,336),82)

    def test_forecast_accounts_for_cooldowns_and_enabled_items(self):
        life=make_life(312)
        schedule=(312,313,320,328,332,336,337)
        unrestricted=forecast(life,schedule)
        limited=forecast(life,schedule,attempts=1)
        only_free=forecast(life,schedule,products=set())
        self.assertGreaterEqual(limited,unrestricted)
        self.assertGreaterEqual(only_free,unrestricted)
        life.cooldowns={a:335 for a in ITEMS}
        self.assertGreaterEqual(forecast(life,schedule),unrestricted)

    def test_reported_settings_solo_budget_boundary_and_growth_completion(self):
        s,products=reported_settings()
        before=deepcopy((s,products))
        scenario=Scenario(user_count=10,hours=2160,seed=42,profile='regular',adaptive=True,
             growth_visits=4,care_per_visit=3,initial_tokens=0,initial_points=0,
             egg_reserve=0,daily_points=60,care_strategy='growth_goal',exchange_mode='auto')
        body=MatrixRequest(scenario=scenario,point_levels=[60,175],exchange_rates=[30])
        r=run_matrix(body,s,products)
        low,high=r['rows']
        self.assertEqual(low['failures'],10)
        self.assertEqual(low['adult_reached'],0)
        self.assertEqual(high['failures'],0)
        self.assertEqual(high['adult_reached'],10)
        self.assertEqual(high['settlements'],10)
        self.assertLess(high['growth_check_delays'],100)
        self.assertGreater(high['goal_free_actions'],0)
        self.assertTrue(all(x['token_reconciled'] and x['points_reconciled'] for x in r['rows']))
        self.assertEqual(r['goal_policy']['version'],2)
        self.assertFalse(r['goal_policy']['friend_help'])
        self.assertFalse(r['live_write'])
        self.assertEqual((s,products),before)

    def test_fixed_mode_has_no_new_preparation_metadata(self):
        s,products=reported_settings()
        r=run_matrix(MatrixRequest(scenario=Scenario(user_count=1,hours=48,care_strategy='fixed'),
                                   point_levels=[60],exchange_rates=[30]),s,products)
        self.assertNotIn('goal_policy',r)
        self.assertNotIn('goal_paid_actions',r['rows'][0])


if __name__=='__main__':
    unittest.main()
