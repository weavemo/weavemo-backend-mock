# tests/test_w08_journey_economy.py
"""Operating solo travel projection and per-lifecycle, pre-visit wallet snapshots."""
import unittest
from copy import deepcopy
from pydantic import ValidationError

from services.simulation_clock import EventClock
from services.simulation_collection import CollectionRunner
from services.simulation_defaults import default_profile
from services.simulation_egg import EggConfig, SPECIES
from services.simulation_growth import GrowthPhase
from services.simulation_journey import journey_plan
from services.simulation_lifecycle import LifecycleConfig
from services.simulation_matrix import MatrixRequest, run_matrix
from services.simulation_run import Scenario
from services.world_simulation import Simulation


def make_settings():
    d = default_profile(version=2)['overrides']
    egg = d.pop('egg')
    weights = egg.pop('weights')
    d['growth'].update(phase_days=[1]*6, phase_decay_rates=[.0001]*6,
                       initial_energy=100, growth_required_energy=70)
    d['mystery']['activity_reward_tokens'] = 2
    return {**d, 'egg': {'settings': egg, 'weights': [
        {'species_key': k, **v} for k,v in weights.items()]},
        'mystery': {'settings':d['mystery']}, 'xp': {},
        'journey': {'travel_hours':24, 'energy_divisor':3}}


class JourneyTests(unittest.TestCase):
    def test_operating_formula_resets_each_leg(self):
        s = make_settings()
        for energy,days in ((1,54),(2,30),(3,18),(4,18),(5,12)):
            with self.subTest(energy=energy):
                plan = journey_plan('solo_operating',energy,s)
                self.assertEqual(plan['projected_hours'],days*24)
                self.assertEqual(plan['leg_count'],6)
                self.assertTrue(plan['gate_departure_resets_cursor'])
                self.assertFalse(plan['friend_help'])
                self.assertFalse(plan['destination_availability_modelled'])

    def test_travel_configuration_not_hardcoded(self):
        s = make_settings()
        s['journey'].update(travel_hours=12,energy_divisor=2.5)
        self.assertEqual(journey_plan('solo_operating',3,s)['projected_hours'],216)

    def test_invalid_or_missing_operating_data_is_not_replaced_by_default(self):
        self.assertEqual(journey_plan('legacy',3,None)['projected_hours'],3)
        for bad in (None,{}, {'journey':{'travel_hours':0,'energy_divisor':3}},
                    {'journey':{'travel_hours':24,'energy_divisor':0}},
                    {'journey':{'travel_hours':24,'energy_divisor':True}},
                    {'journey':{'travel_hours':24,'energy_divisor':float('nan')}},
                    {'journey':{'travel_hours':8760,'energy_divisor':3}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                journey_plan('solo_operating',3,bad)
        with self.assertRaises(ValidationError):
            Scenario(travel_model='solo_operating',journey_energy=6)

    def test_wallet_events_do_not_use_cutoff_balance(self):
        sim=Simulation(1,42)
        sim.users[0].tokens=10
        clock=EventClock(sim)
        egg=EggConfig(10,5,100,.5,2,tuple((s,1,True) for s in sorted(SPECIES)))
        phase=GrowthPhase.from_settings(1,.0001,20,9,4.5)
        runner=CollectionRunner(clock,egg,LifecycleConfig((phase,)*6,100,70,30,5,5),
                                2,432,free_first=True,purchase=False)
        clock.schedule(8,0)
        runner.advance(154)
        stats=runner.wallet_milestones()
        self.assertEqual(stats['adult_tokens']['mean'],10)
        self.assertEqual(stats['arrival_tokens']['sample_count'],0)
        self.assertIsNone(stats['arrival_tokens']['mean'])
        sim.users[0].change_tokens(99)
        runner.advance(432)
        stats=runner.wallet_milestones()
        self.assertEqual(stats['arrival_tokens']['mean'],109)
        self.assertEqual(stats['journey_net_tokens']['mean'],99)
        self.assertAlmostEqual(stats['egg_to_arrival_days']['mean'],578/24)
        sim.users[0].change_tokens(50)
        runner.advance(24)
        self.assertEqual(runner.wallet_milestones(),stats)

    def test_matrix_arrivals_are_delayed_without_altering_growth_or_ledgers(self):
        s=make_settings()
        before=deepcopy(s)
        base=dict(user_count=2, hours=240, seed=42, profile='regular',
                  initial_tokens=0, initial_points=0, daily_points=60,
                  care_strategy='growth_goal',adaptive=True,growth_visits=4,care_per_visit=3)
        def run(**kwargs):
            return run_matrix(MatrixRequest(scenario=Scenario(**{**base,**kwargs}),
                              point_levels=[60],exchange_rates=[13]),s)
        a=run()
        b=run(travel_model='solo_operating')
        legacy,solo=a['rows'][0],b['rows'][0]
        self.assertEqual(legacy['adult_reached'],2)
        self.assertEqual(solo['adult_reached'],2)
        self.assertEqual(legacy['settlements'],2)
        self.assertEqual(solo['settlements'],0)
        self.assertEqual(solo['active_journey'],2)
        self.assertEqual(solo['adult_timing'],legacy['adult_timing'])
        self.assertEqual(solo['wallet_milestones']['adult_tokens'],legacy['wallet_milestones']['adult_tokens'])
        self.assertEqual(solo['wallet_milestones']['arrival_tokens']['sample_count'],0)
        c=run(travel_model='solo_operating',hours=720)
        row=c['rows'][0];stats=row['wallet_milestones']
        self.assertEqual(c['journey_projection']['projected_hours'],432)
        self.assertEqual(row['settlements'],2)
        self.assertEqual(stats['arrival_tokens']['sample_count'],2)
        self.assertAlmostEqual(stats['egg_to_arrival_days']['mean']-row['adult_timing']['egg_to_adult_days']['mean'],18)
        self.assertEqual(stats['journey_net_tokens']['mean'],
                         stats['arrival_tokens']['mean']-stats['adult_tokens']['mean'])
        for r in (legacy,solo,row):
            self.assertTrue(r['token_reconciled'] and r['points_reconciled'])
        self.assertEqual(s,before)


if __name__=='__main__':
    unittest.main()
