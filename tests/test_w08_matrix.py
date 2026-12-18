# tests/test_w08_matrix.py
import unittest
from copy import deepcopy
from pydantic import ValidationError
from services.simulation_defaults import default_profile
from services.simulation_matrix import MatrixRequest, run_matrix, estimate_case_work
from services.simulation_run import Scenario, run_scenario
from services.simulation_compare import Comparison, compare, apply_draft

def settings():
    d=default_profile(version=2)['overrides']
    egg=d.pop('egg')
    weights=egg.pop('weights')
    return {**d,'egg':{'settings':egg,'weights':[{'species_key':s,**row} for s,row in weights.items()]},
            'mystery':{'settings':d['mystery']},'xp':{},'journey':{}}

class MatrixTest(unittest.TestCase):
    def body(self,**kwargs):
        return MatrixRequest(**{'scenario':Scenario(user_count=1,hours=720,initial_tokens=0,egg_reserve=0,daily_points=60),**kwargs})

    def test_all_15_combinations_cover_requested_grid(self):
        r=run_matrix(self.body(egg_mode='as_configured'),settings())
        self.assertEqual(r['case_count'],15)
        self.assertEqual({(x['daily_points'],x['points_per_token']) for x in r['rows']},
                         {(p,q) for p in (60,120,175) for q in (30,25,20,15,10)})
        self.assertTrue(all(x['token_reconciled'] and x['points_reconciled'] for x in r['rows']))

    def test_30_day_point_accumulation_and_exchange_remainder(self):
        r=run_matrix(self.body(egg_mode='as_configured',point_levels=[60,175],exchange_rates=[30,25]),settings())
        by={(x['daily_points'],x['points_per_token']):x for x in r['rows']}
        self.assertEqual(by[60,30]['exchange_tokens'],60)
        self.assertEqual(by[175,30]['exchange_tokens'],175)
        self.assertEqual(by[175,25]['exchange_tokens'],210)
        for (p,q),x in by.items():
            self.assertEqual(x['points_earned'],p*30)
            self.assertEqual(x['points_earned'],x['points_exchanged']+x['points_remaining'])
            self.assertEqual(x['points_exchanged'],x['exchange_tokens']*q)

    def test_no_acquisition_rates_are_unknown_not_zero(self):
        r=run_matrix(self.body(egg_mode='as_configured',point_levels=[60],exchange_rates=[30]),settings())
        x=r['rows'][0]
        self.assertEqual(x['acquisitions'],0)
        self.assertIsNone(x['failure_rate_pct'])
        self.assertIsNone(x['adult_rate_pct'])
        self.assertIsNone(x['settlement_rate_pct'])

    def test_free_only_virtual_acquisition_and_no_mutation(self):
        s=settings(); before=deepcopy(s)
        body=self.body(egg_mode='free_only',point_levels=[60],exchange_rates=[30],draft={'growth':{'initial_energy':90}})
        original=body.model_dump()
        r=run_matrix(body,s)
        self.assertEqual(s,before)
        self.assertEqual(body.model_dump(),original)
        self.assertFalse(r['live_write'])
        self.assertFalse(r['current_flags']['free_claim_enabled'])
        self.assertTrue(r['virtual_flags']['free_claim_enabled'])
        self.assertFalse(r['virtual_flags']['purchase_enabled'])
        self.assertEqual(r['rows'][0]['acquisitions'],1)
        self.assertEqual(r['rows'][0]['egg_spent'],0)

    def test_draft_is_allowlisted_and_existing_compare_unchanged(self):
        s=settings(); b=self.body(point_levels=[60],exchange_rates=[30],draft={'system':{'enabled':True}})
        with self.assertRaises(ValueError):
            run_matrix(b,s)
        scenario=Scenario(user_count=1,hours=24,daily_points=60)
        overrides={'exchange':{'points_per_token':15}}
        pair=compare(Comparison(scenario=scenario,draft=overrides),s)
        self.assertEqual(pair['current'],run_scenario(scenario,s))
        self.assertEqual(pair['draft']['economy'],run_scenario(scenario,apply_draft(s,overrides))['economy'])

    def test_matrix_input_validation_and_work_limit(self):
        for kwargs in ({'point_levels':[60,60]},{'exchange_rates':[0]},
                       {'point_levels':[176]},{'exchange_rates':[True]},
                       {'scenario':Scenario(user_count=1000,hours=720,adaptive=True,care_per_visit=3)}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValidationError):
                self.body(**kwargs)
        case=Scenario(user_count=200,hours=8760,adaptive=False)
        with self.assertRaises(ValidationError):
            self.body(scenario=case)
        self.assertLess(estimate_case_work(MatrixRequest().scenario)*15,1500000)

    def test_repeatability_and_save_mode(self):
        s=settings()
        body=self.body(egg_mode='as_configured',point_levels=[175],exchange_rates=[30],
                       scenario=Scenario(user_count=1,hours=720,initial_tokens=0,exchange_mode='save'))
        a=run_matrix(body,s)
        self.assertEqual(a,run_matrix(body,s))
        self.assertEqual(a['rows'][0]['exchange_tokens'],0)
        self.assertEqual(a['rows'][0]['points_remaining'],5250)

    def test_matrix_controlled_fields_take_precedence(self):
        b=self.body(egg_mode='free_only',point_levels=[60],exchange_rates=[30],
            draft={'egg':{'free_claim_enabled':False,'purchase_enabled':True},
                   'exchange':{'points_per_token':12,'is_enabled':False}})
        r=run_matrix(b,settings())
        self.assertTrue(r['virtual_flags']['free_claim_enabled'])
        self.assertFalse(r['virtual_flags']['purchase_enabled'])
        self.assertTrue(r['virtual_exchange_enabled'])
        self.assertEqual(r['rows'][0]['points_per_token'],30)
