# tests/test_w08_care_goal.py
import unittest
from copy import deepcopy
from pydantic import ValidationError

from services.simulation_care_goal import required_energy_until, goal_action
from services.simulation_growth import GrowthPhase
from services.simulation_lifecycle import Lifecycle, LifecycleConfig, ITEMS
from services.simulation_defaults import default_profile
from services.simulation_run import Scenario, run_scenario
from services.simulation_matrix import MatrixRequest, run_matrix


def fixture():
    d=default_profile(version=2)['overrides']
    egg=d.pop('egg')
    weights=egg.pop('weights')
    egg['free_claim_enabled']=True
    d['growth'].update(phase_days=[1]*6,phase_decay_rates=[3]*6,
        initial_energy=100,growth_required_energy=50,low_energy_threshold=20,
        matched_recovery=30,food_water_recovery=20,other_recovery=10,
        care_cooldown_hours=4,choice_interval_hours=8)
    s={**d,'egg':{'settings':egg,'weights':[{'species_key':k,**v} for k,v in weights.items()]},
       'mystery':{'settings':d['mystery']},'xp':{},'journey':{}}
    products=[dict(care_item_key=item,token_price=1,category='care',is_enabled=True)
              for item in ITEMS.values() if item]
    return s,products


def scenario(**kwargs):
    values=dict(user_count=10,hours=240,seed=42,initial_tokens=20,daily_points=0,
        profile='regular',adaptive=True,growth_visits=4,care_per_visit=3,
        care_target=90,care_strategy='growth_goal',egg_reserve=0)
    values.update(kwargs)
    return Scenario(**values)


class GoalTests(unittest.TestCase):
    def life(self,decay=1):
        phase=GrowthPhase.from_settings(1,decay,30,20,10)
        phase2=GrowthPhase.from_settings(1,decay*2,30,20,10)
        return Lifecycle(LifecycleConfig((phase,phase2,phase,phase,phase,phase),100,50,20,4,8))

    def test_before_next_visit_and_growth_check(self):
        life=self.life()
        self.assertEqual(required_energy_until(life,10),30)
        self.assertEqual(required_energy_until(life,24),74)
        self.assertEqual(required_energy_until(life,30),74)
        self.assertEqual(required_energy_until(life,48),122)
        self.assertEqual(required_energy_until(life,0),0)

    def test_final_phase_needs_no_energy_after_departure(self):
        life=self.life()
        life.phase=6
        self.assertEqual(required_energy_until(life,72),74)

    def test_goal_chooses_free_without_purchase(self):
        life=self.life(3)
        life.energy=50
        life.choice_until=10
        available=['feed','water','sleep']
        prices={'companion_food':1,'fresh_water':1}
        self.assertEqual(goal_action(life,available,{},prices,10,3,60),('sleep',0))
        self.assertEqual(goal_action(life,available,{},prices,10,1,70),('feed',1))
        self.assertEqual(goal_action(life,available,{},prices,10,2,70),('sleep',0))
        self.assertEqual(goal_action(life,available,{},prices,0,1,70),('sleep',0))
        self.assertIsNone(goal_action(life,['feed'],{},prices,0,3,70))
        self.assertIsNone(goal_action(life,available,{},prices,10,3,50))
        self.assertEqual(goal_action(life,['feed'],{'companion_food':1},prices,0,1,70),('feed',0))

    def test_goal_budget_bounds_and_deterministic_ties(self):
        life=self.life(3)
        life.energy=50
        life.choice_until=10
        actions=['feed','water','sleep']
        prices={'companion_food':2,'fresh_water':1}
        self.assertEqual(goal_action(life,actions,{},prices,2,1,70),('water',1))
        self.assertEqual(goal_action(life,actions,{},prices,1,2,80),('sleep',0))
        self.assertEqual(goal_action(life,list(reversed(actions)),{},prices,1,2,80),('sleep',0))
        self.assertIsNone(goal_action(life,['feed'],{},prices,1,2,80))

    def test_goal_is_opt_in_and_invalid_strategy_rejected(self):
        self.assertEqual(Scenario().care_strategy,'fixed')
        with self.assertRaises(ValidationError):
            Scenario(care_strategy='friend_help')
        s,products=fixture()
        a=run_scenario(scenario(care_strategy='fixed'),s,products)
        self.assertNotIn('goal_paid_actions',a['diagnostics'])

    def test_solo_budget_boundary_not_magic_success(self):
        s,products=fixture()
        low=run_scenario(scenario(initial_tokens=0),s,products)
        high=run_scenario(scenario(initial_tokens=20),s,products)
        d=high['diagnostics']
        self.assertEqual(low['failures'],10)
        self.assertEqual(low['diagnostics']['adult_reached'],0)
        self.assertEqual(low['diagnostics']['care_spent'],0)
        self.assertEqual(high['failures'],0)
        self.assertEqual(d['adult_reached'],10)
        self.assertGreater(d['goal_free_actions'],0)
        self.assertGreater(d['goal_paid_actions'],0)
        self.assertEqual(d['goal_paid_actions']+d['goal_no_purchase_actions'],sum(d['care_actions'].values()))
        self.assertFalse(d['friend_help_modelled'])
        self.assertTrue(high['economy']['reconciled'])
        self.assertTrue(d['points_reconciled'])

    def test_sufficient_budget_cost_less_than_fixed(self):
        s,products=fixture()
        fixed=run_scenario(scenario(initial_tokens=100,care_strategy='fixed'),s,products)
        goal=run_scenario(scenario(initial_tokens=100),s,products)
        self.assertEqual(fixed['diagnostics']['adult_reached'],10)
        self.assertEqual(goal['diagnostics']['adult_reached'],10)
        self.assertLess(goal['diagnostics']['care_spent'],fixed['diagnostics']['care_spent'])

    def test_fixed_target_does_not_override_growth_goal(self):
        s,products=fixture()
        a=run_scenario(scenario(care_target=1),s,products)
        b=run_scenario(scenario(care_target=100),s,products)
        self.assertEqual(a['economy'],b['economy'])
        self.assertEqual(a['diagnostics'],b['diagnostics'])

    def test_no_friend_or_extra_rewards_added_and_matrix_immutable(self):
        s,products=fixture()
        before=deepcopy((s,products))
        req=MatrixRequest(scenario=scenario(initial_tokens=0),point_levels=[0,60,175],exchange_rates=[30,10])
        r=run_matrix(req,s,products)
        self.assertEqual(r,run_matrix(req,s,products))
        self.assertEqual((s,products),before)
        self.assertEqual(r['case_count'],6)
        self.assertEqual(r['scenario']['care_strategy'],'growth_goal')
        self.assertFalse(r['live_write'])
        for row in r['rows']:
            self.assertEqual(row['activity_tokens'],0)
            self.assertTrue(row['points_reconciled'])
            self.assertTrue(row['token_reconciled'])
            self.assertIn('growth_check_delays',row)
            self.assertIn('goal_target_unmet_visits',row)

    def test_sparse_schedule_and_no_visits(self):
        s,products=fixture()
        for adaptive in (False,True):
            b=scenario(profile='intermittent',adaptive=adaptive,growth_visits=0)
            r=run_scenario(b,s,products)
            self.assertEqual(r["visits"],40) # Day indexes 0, 3, 5, 7
            self.assertTrue(r['economy']['reconciled'])
        r=run_scenario(scenario(profile='neglect',adaptive=True,growth_visits=0),s,products)
        self.assertEqual(r['visits'],0)
        self.assertIsNone(r['diagnostics']['goal_mean_target'])
        self.assertEqual(r['acquisitions'],0)

    def test_needed_exchange_preserves_ledgers(self):
        s,products=fixture()
        r=run_scenario(scenario(initial_tokens=0,daily_points=175,exchange_mode='needed'),s,products)
        self.assertTrue(r['economy']['reconciled'])
        self.assertTrue(r['diagnostics']['points_reconciled'])
        self.assertGreater(r['diagnostics']['points_exchanged'],0)

    def test_horizon_ends_at_last_visit(self):
        s,products=fixture()
        r=run_scenario(scenario(hours=8,profile='regular',adaptive=False,initial_tokens=0),s,products)
        self.assertEqual(r['acquisitions'],10)
        self.assertEqual(r['diagnostics']['care_spent'],0)
        self.assertEqual(r['diagnostics']['goal_care_visits'],0)
        self.assertTrue(r['economy']['reconciled'])


if __name__=='__main__':
    unittest.main()
