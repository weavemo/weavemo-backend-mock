# tests/test_w08_default_catalog.py
"""Default catalog regression tests: no actual credentials, DB or writes."""
import unittest
from copy import deepcopy
from services.simulation_default_catalog import build_default_catalog, CATALOG_RPCS, TABLE_FIELDS
from services.simulation_defaults import default_profile
from services.simulation_settings import SECTIONS

class DefaultCatalogTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.sections = {name:{'ok':True,'value':{'sample':name}} for name in SECTIONS}
        self.catalogs = {
            'admin_shop_catalog': {'ok':True,'value':{'products':[
                {'key':'food','category':'care','token_price':3,'is_enabled':True,'private':'omit'},
                {'key':'chair','category':'decoration','token_price':10,'is_enabled':False}]}},
            'admin_collection_catalog': {'ok':True,'value':{'settings':{'new_multiplier':2},'fragments':[{'id':'f','drop_weight':1}]}},
            'admin_premium_catalog': {'ok':True,'value':{'features':[{'feature_key':'community_post','premium_required':False},{'feature_key':'weekly_detail','premium_required':True}]}},
            'admin_world_codex_catalog_v1': {'ok':True,'value':{'rules':[{'reward_key':'a','is_enabled':False,'token_amount':5}], 'claim_counts':{'a':42}}},
            'get_world_restoration_config_v2':{'ok':True,'value':{'config_version':2,'config':{'exploration_enabled':False}}},
            'admin_system_catalog': {'ok':True,'value':{'world_v2':{'enabled':False},'audit':[{'admin_id':100}]}},
        }
        self.tables = {name:[{'key':'default'}] for name in TABLE_FIELDS}

    def section(self,name):
        self.calls.append(('section',name))
        return self.sections[name]
    def rpc(self,name):
        self.calls.append(('rpc',name))
        return self.catalogs[name]
    def table(self,name,fields):
        self.calls.append(('table',name))
        self.assertEqual(fields,TABLE_FIELDS[name])
        return self.tables[name]
    def run_catalog(self,**kwargs):
        return build_default_catalog(self.section,self.rpc,self.table,**kwargs)

    def test_covers_all_areas_and_reads_once(self):
        r=self.run_catalog()
        self.assertEqual(len(r['areas']),18)
        self.assertEqual(len(r['unavailable_reads']),0)
        self.assertEqual(len(self.calls),len(SECTIONS)+len(CATALOG_RPCS)+len(TABLE_FIELDS))
        self.assertEqual(len(set(self.calls)),len(self.calls))
        self.assertEqual(sum(r['counts'].values()),18)
        self.assertFalse(r['live_write'])
        self.assertFalse(r['atomic_snapshot'])

    def test_defaults_are_separate_from_current_and_unmodeled(self):
        r=self.run_catalog()
        self.assertEqual(r['areas']['exchange']['default']['points_per_token'],12)
        self.assertEqual(r['areas']['journey']['default']['cooldown_minutes'],480)
        self.assertFalse(r['areas']['journey']['simulation_override'])
        self.assertEqual(r['areas']['xp']['status'],'provisional_default')
        self.assertEqual(r['areas']['xp']['default']['daily_xp_cap'],175)
        self.assertFalse(r['areas']['xp']['simulation_override'])
        self.assertEqual(r['areas']['journey']['default']['puzzle_minutes'],[6,8,10,15,20])
        self.assertEqual(r['areas']['care_prices']['default'][-1]['token_price'],8)
        self.assertFalse(r['areas']['care_prices']['simulation_override'])
        self.assertEqual(r['executable_overrides'],default_profile()['overrides'])
        self.assertFalse(r['executable_overrides']['egg']['free_claim_enabled'])
        self.assertFalse(r['executable_overrides']['egg']['purchase_enabled'])

    def test_v3_reviewed_rate_never_changes_operating_rate(self):
        self.sections['exchange']={'ok':True,'value':{
            'points_per_token':30,'max_tokens_per_exchange':1000,'is_enabled':True}}
        before=deepcopy(self.sections)
        r=self.run_catalog()
        a=r['areas']['exchange']
        self.assertEqual(a['default_source'],'default_v3')
        self.assertEqual(a['current']['points_per_token'],30)
        self.assertEqual(a['current']['max_tokens_per_exchange'],1000)
        self.assertEqual(a['default']['points_per_token'],12)
        self.assertEqual(r['version'],3)
        self.assertEqual(r['status'],'provisional')
        self.assertEqual(set(r['reviewed_fields']),{'exchange.points_per_token','egg'})
        self.assertFalse(r['live_write'])
        self.assertEqual(self.sections,before)

    def test_read_error_is_visible_and_does_not_promote_default(self):
        self.catalogs['admin_shop_catalog']={'ok':False,'reason':'secret error'}
        self.sections['egg']={'ok':False}
        r=self.run_catalog()
        for name in ('shop','decoration'):
            a=r['areas'][name]
            self.assertEqual(a['status'],'unavailable')
            self.assertIsNone(a['review_candidate'])
        self.assertEqual(r['areas']['care_prices']['status'],'provisional_default')
        self.assertEqual(r['areas']['care_prices']['read_status'],'unavailable')
        self.assertEqual(len(r['areas']['care_prices']['default']),6)
        self.assertEqual(r['areas']['egg']['status'],'provisional_default')
        self.assertEqual(r['areas']['egg']['read_status'],'unavailable')
        self.assertIn('egg',r['unavailable_reads'])
        self.assertNotIn('secret error',str(r))
        self.assertEqual(r['areas']['xp']['read_status'],'available')

    def test_current_reference_is_detached_from_inputs_and_default(self):
        before=deepcopy((self.sections,self.catalogs,self.tables))
        r=self.run_catalog()
        r['areas']['xp']['current']['sample']='changed'
        r['areas']['xp']['review_candidate']['mood_xp']=99
        r['areas']['egg']['default']['base_token_price']=9
        r['areas']['care_prices']['current'][0]['token_price']=90
        self.assertEqual((self.sections,self.catalogs,self.tables),before)
        self.assertEqual(self.run_catalog()['areas']['xp']['current']['sample'],'xp')
        self.assertEqual(r['areas']['xp']['default']['mood_xp'],21)
        self.assertEqual(self.run_catalog()['areas']['egg']['default']['base_token_price'],100)

    def test_only_configuration_fields_and_empty_catalog(self):
        r=self.run_catalog()
        self.assertNotIn('private',str(r))
        self.assertNotIn('claim_counts',str(r))
        self.assertNotIn('admin_id',str(r))
        self.assertEqual(len(r['areas']['care_prices']['current']),1)
        self.assertEqual(len(r['areas']['decoration']['current']),1)
        self.assertEqual(len(r['areas']['community']['current']),1)
        self.catalogs['admin_shop_catalog']['value']['products']=[]
        a=self.run_catalog()['areas']['shop']
        self.assertEqual(a['current'],[])
        self.assertEqual(a['status'],'current_reference')

    def test_authorization_errors_propagate(self):
        class Forbidden(Exception): pass
        def deny(name):
            raise Forbidden('denied')
        with self.assertRaises(Forbidden):
            build_default_catalog(deny,self.rpc,self.table,propagate=(Forbidden,))

    def test_restoration_top_level_contract(self):
        self.catalogs['get_world_restoration_config_v2']={'config_version':3,'config':{'exploration_enabled':False}}
        self.assertEqual(self.run_catalog()['areas']['restoration']['current']['config_version'],3)


    def test_v3_frozen_reference_does_not_follow_current_changes(self):
        self.sections['journey']={'ok':True,'value':{'puzzle_minutes':[5,8,10,15,20]}}
        first=self.run_catalog()
        self.assertEqual(first['areas']['journey']['default']['puzzle_minutes'][0],6)
        self.assertEqual(first['areas']['journey']['current']['puzzle_minutes'][0],5)
        self.assertEqual(first['reference_sources']['journey']['stage'],'W08-09G-4A')
        self.assertFalse(first['areas']['journey']['simulation_override'])
        first['areas']['care_prices']['default'][0]['token_price']=100
        first['reference_sources']['journey']['config_version']=99
        second=self.run_catalog()
        self.assertEqual(second['areas']['care_prices']['default'][0]['token_price'],1)
        self.assertEqual(second['reference_sources']['journey']['config_version'],3)
