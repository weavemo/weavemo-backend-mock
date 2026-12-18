# tests/test_w08_post_arrival_study.py
"""Post-arrival budget order, timing, affordability, cap and ledger regression."""
import unittest
from copy import deepcopy
from pydantic import ValidationError

from services.simulation_activity import ActivityPolicy, ActivityRunner
from services.simulation_clock import EventClock
from services.simulation_defaults import default_profile
from services.simulation_egg import EggConfig, SPECIES
from services.simulation_growth import GrowthPhase
from services.simulation_lifecycle import LifecycleConfig
from services.simulation_matrix import MatrixRequest, run_matrix
from services.simulation_post_arrival import PostArrivalPlan, PostArrivalStudy
from services.simulation_run import Scenario, run_scenario
from services.world_simulation import Simulation


def runner_fixture(initial=40, restore=50, decor=30, decay=.0001, maximum=100):
    sim=Simulation(1,42)
    sim.users[0].tokens=initial
    clock=EventClock(sim)
    egg=EggConfig(10,5,maximum,.5,2,tuple((s,1,True) for s in sorted(SPECIES)))
    phase=GrowthPhase.from_settings(1,decay,20,9,4.5)
    growth=LifecycleConfig((phase,)*6,100,70,30,5,5)
    runner=ActivityRunner(clock,egg,growth,2,3,free_first=True,purchase=True,
                          policy=ActivityPolicy())
    runner.post_arrival_study=PostArrivalStudy(
        PostArrivalPlan(restoration_budget=restore,decoration_budget=decor),runner)
    return runner


def visit(runner, hour):
    runner.clock.schedule(hour,0)
    runner.advance(hour-runner.clock.simulation.elapsed_hours)


def summary(runner):
    return runner.post_arrival_study.summary()


def settings_fixture():
    d=default_profile(version=2)['overrides']
    egg=d.pop('egg')
    weights=egg.pop('weights')
    d['growth'].update(phase_days=[1]*6,phase_decay_rates=[.0001]*6,initial_energy=100,growth_required_energy=70)
    d['mystery']['activity_reward_tokens']=2
    return {**d,'egg':{'settings':egg,'weights':[{'species_key':k,**v} for k,v in weights.items()]},
            'mystery':{'settings':d['mystery']},'xp':{},'journey':{'travel_hours':24,'energy_divisor':3}}


class PostArrivalTests(unittest.TestCase):
    def test_strict_validation(self):
        for bad in (-1,1_000_001,2.5,True,'50'):
            with self.subTest(bad=bad),self.assertRaises(ValidationError):
                PostArrivalPlan(restoration_budget=bad,decoration_budget=0)
        plan=PostArrivalPlan(restoration_budget=0,decoration_budget=0)
        with self.assertRaises(ValidationError):
            Scenario(post_arrival=plan)
        with self.assertRaises(ValidationError):
            Scenario(travel_model='solo_operating',exchange_mode='save',post_arrival=plan)
        with self.assertRaises(ValidationError):
            MatrixRequest(scenario=Scenario(travel_model='solo_operating',post_arrival=plan),egg_mode='free_only')

    def test_no_early_spending(self):
        r=runner_fixture(initial=500)
        visit(r,8)
        r.advance(146) # adult at 154; arrival at 157.
        m=summary(r)
        self.assertEqual(m['first_adult_users'],1)
        self.assertEqual(m['first_arrival_users'],0)
        self.assertEqual(m['restoration_spent'],0)
        self.assertEqual(m['first_adult_wallet']['mean'],500)
        self.assertIsNone(m['first_arrival_wallet']['mean'])
        self.assertEqual(r.economy.summary()['spent'],0)

    def test_order_insufficient_funds_and_exact_delays(self):
        r=runner_fixture()
        visit(r,8);visit(r,168)
        m=summary(r)
        self.assertEqual(m['first_arrival_wallet']['mean'],40)
        self.assertEqual(m['waiting_restoration_users'],1)
        self.assertEqual(m['restoration_spent'],0)
        r.economy.post(0,'test_income',10);visit(r,180)
        m=summary(r)
        self.assertEqual(m['waiting_decoration_users'],1)
        self.assertEqual(m['restoration_spent'],50)
        self.assertEqual(m['decoration_spent'],0)
        self.assertEqual(m['post_restoration_wallet']['mean'],0)
        self.assertAlmostEqual(m['first_arrival_to_restoration_days']['mean'],(180-157)/24)
        r.economy.post(0,'test_income',30);visit(r,192)
        m=summary(r)
        self.assertEqual(m['waiting_second_egg_users'],1)
        self.assertEqual(m['decoration_spent'],30)
        self.assertEqual(m['second_egg_users'],0)
        r.economy.post(0,'test_income',15);visit(r,204)
        m=summary(r)
        self.assertEqual(m['next_egg_price'],15)
        self.assertEqual(m['second_egg_users'],1)
        self.assertEqual(m['second_egg_spent'],15)
        self.assertEqual(m['post_second_egg_wallet']['mean'],0)
        self.assertAlmostEqual(m['first_arrival_to_second_egg_days']['mean'],(204-157)/24)
        self.assertEqual([e.source for e in r.economy.entries if e.delta<0],
                         ['virtual_restoration_budget','virtual_decoration_budget','egg_purchase'])
        self.assertTrue(m['budget_reconciled'] and r.economy.summary()['reconciled'])

    def test_same_visit_and_third_egg_blocked(self):
        r=runner_fixture(initial=500)
        visit(r,8);visit(r,168)
        m=summary(r)
        self.assertEqual(m['restoration_budget_completed_users'],1)
        self.assertEqual(m['decoration_budget_completed_users'],1)
        self.assertEqual(m['second_egg_users'],1)
        self.assertEqual(m['post_second_egg_wallet']['mean'],405)
        visit(r,336);visit(r,348)
        m=summary(r)
        self.assertEqual(m['second_adult_users'],1)
        self.assertEqual(m['second_arrival_users'],1)
        self.assertEqual(r.states[0].acquisitions,2)
        self.assertEqual(r.economy.summary()['spent'],95)
        self.assertTrue(m['budget_reconciled'])

    def test_zero_budgets_and_capped_egg_price(self):
        r=runner_fixture(initial=12,restore=0,decor=0,maximum=12)
        visit(r,8);visit(r,168)
        m=summary(r)
        self.assertEqual(m['restoration_budget_completed_users'],1)
        self.assertEqual(m['decoration_budget_completed_users'],1)
        self.assertEqual(m['second_egg_users'],1)
        self.assertEqual(m['next_egg_price'],12)
        self.assertEqual(len(r.economy.entries),1)
        self.assertEqual(m['total_budget_and_second_egg_price'],12)
        self.assertTrue(m['budget_reconciled'])

    def test_first_failure_never_buys_a_replacement(self):
        r=runner_fixture(initial=500,decay=10)
        visit(r,8);visit(r,168);visit(r,180)
        m=summary(r)
        self.assertEqual(m['first_failed_users'],1)
        self.assertEqual(m['first_arrival_users'],0)
        self.assertEqual(m['second_egg_users'],0)
        self.assertEqual(r.states[0].acquisitions,1)
        self.assertEqual(r.economy.summary()['spent'],0)
        self.assertTrue(m['budget_reconciled'])

    def test_second_failure_never_buys_a_third(self):
        r=runner_fixture(initial=500)
        visit(r,8);visit(r,168)
        r.advance(2)
        r.states[0].life.energy=0
        visit(r,336);visit(r,348)
        m=summary(r)
        self.assertEqual(m['second_failed_users'],1)
        self.assertEqual(m['second_arrival_users'],0)
        self.assertEqual(r.states[0].acquisitions,2)
        self.assertTrue(m['budget_reconciled'])

    def test_paid_egg_preserves_existing_reserve_check(self):
        r=runner_fixture(initial=100)
        r.egg_reserve=10
        visit(r,8);visit(r,168)
        m=summary(r)
        self.assertEqual(m['waiting_second_egg_users'],1)
        self.assertEqual(m['post_decoration_wallet']['mean'],20)
        self.assertEqual(m['second_egg_users'],0)
        r.economy.post(0,'test_income',5);visit(r,180)
        self.assertEqual(summary(r)['post_second_egg_wallet']['mean'],10)

    def test_matrix_opt_in_and_read_only(self):
        s=settings_fixture();original=deepcopy(s)
        base=dict(user_count=3,hours=1700,seed=42,profile='regular',initial_tokens=0,
                  initial_points=0,care_strategy='growth_goal',adaptive=True,growth_visits=4,
                  care_per_visit=3,travel_model='solo_operating')
        legacy=run_matrix(MatrixRequest(scenario=Scenario(**base),point_levels=[60],exchange_rates=[13]),s)
        self.assertNotIn('post_arrival_study',legacy['rows'][0])
        plan=PostArrivalPlan(restoration_budget=50,decoration_budget=30)
        result=run_matrix(MatrixRequest(scenario=Scenario(**base,post_arrival=plan),
                          point_levels=[60],exchange_rates=[13,12],egg_mode='free_and_paid'),s)
        for r in result['rows']:
            m=r['post_arrival_study']
            self.assertEqual(m['first_arrival_users'],3)
            self.assertEqual(m['next_egg_price'],120)
            self.assertEqual(m['second_egg_users'],3)
            self.assertEqual(r['acquisitions'],6)
            self.assertEqual(r['spent'],r['care_spent']+r['egg_spent']+m['restoration_spent']+m['decoration_spent'])
            self.assertTrue(m['budget_reconciled'] and r['token_reconciled'] and r['points_reconciled'])
        self.assertEqual(s,original)
        self.assertFalse(result['live_write'])
        with self.assertRaises(ValueError):
            run_scenario(Scenario(**base,post_arrival=plan),s)

if __name__=='__main__':
    unittest.main()
