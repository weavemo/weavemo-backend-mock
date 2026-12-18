# tests/test_w08_reference_defaults_api.py
"""Tests for the independent defaults routes; database mutation is mocked."""
import unittest
from copy import deepcopy
from unittest.mock import patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from routers import admin_reference_defaults as ref
from routers import admin_operating

PREFIX = '/admin/operating/defaults'
RATE = {'points_per_token': 12, 'max_tokens_per_exchange': 1000, 'is_enabled': True}

class ReferenceDefaultsAPI(unittest.TestCase):
    def setUp(self):
        self.app=FastAPI()
        self.app.include_router(admin_operating.router)
        self.db=object()
        self.user=object()
        self.app.dependency_overrides[ref.get_supabase]=lambda:self.db
        self.app.dependency_overrides[ref.require_admin]=lambda:self.user
        self.session=TestClient(self.app)
        self.calls=[]
        self.response={'ok':True,'live_write':False,'defaults':[
            {'section':'exchange','revision':1,'value':deepcopy(RATE)}]}
        def fake_rpc(db,name,args):
            self.assertIs(db,self.db)
            self.calls.append((name,deepcopy(args)))
            return deepcopy(self.response)
        self.rpc_patch=patch.object(ref,'rpc',side_effect=fake_rpc)
        self.id_patch=patch.object(ref,'identity',return_value=42)
        self.rpc_patch.start()
        self.identity=self.id_patch.start()
        self.addCleanup(self.rpc_patch.stop)
        self.addCleanup(self.id_patch.stop)
        self.addCleanup(self.session.close)

    def body(self,**changes):
        return {'section':'exchange','expected_revision':1,'value':deepcopy(RATE),**changes}

    def test_registered_catalog_calls_only_reference_rpc(self):
        r=self.session.get(PREFIX+'/catalog')
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json(),self.response)
        self.assertEqual(self.calls,[('admin_reference_defaults_catalog_v1',{'p_admin_id':42})])
        self.identity.assert_called_once_with(self.user)

    def test_save_uses_server_identity_and_expected_revision(self):
        value={**RATE,'points_per_token':13}
        self.response={'ok':True,'live_write':False,'changed':True,
                       'default':{'section':'exchange','revision':2,'value':value}}
        r=self.session.post(PREFIX+'/save',json=self.body(value=value))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json(),self.response)
        self.assertEqual(self.calls,[('admin_reference_defaults_save_v1',
            {'p_admin_id':42,'p_section':'exchange','p_expected_revision':1,'p_value':value})])

    def test_noop_save_is_not_revision_increment(self):
        self.response={'ok':True,'live_write':False,'changed':False,
                       'default':{'section':'exchange','revision':1,'value':RATE}}
        r=self.session.post(PREFIX+'/save',json=self.body())
        self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(r.json()['changed'])

    def test_conflict_no_implicit_retry(self):
        self.response={'ok':False,'reason':'version_conflict','current_revision':3}
        r=self.session.post(PREFIX+'/save',json=self.body())
        self.assertEqual(r.status_code,409,r.text)
        self.assertEqual(r.json()['detail'],{'reason':'version_conflict','current_revision':3})
        self.assertEqual(len(self.calls),1)

    def test_invalid_default_and_deny(self):
        for reason, status in (('invalid_default',422),('admin_required',403),
                               ('default_unconfigured',404)):
            with self.subTest(reason=reason):
                self.response={'ok':False,'reason':reason}
                r=self.session.post(PREFIX+'/save',json=self.body())
                self.assertEqual(r.status_code,status,r.text)

    def test_history_section_and_limit(self):
        self.response={'ok':True,'live_write':False,'history':[{'section':'exchange','id':1}]}
        r=self.session.get(PREFIX+'/history',params={'section':'exchange','limit':5})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.calls,[('admin_reference_defaults_history_v1',
            {'p_admin_id':42,'p_section':'exchange','p_limit':5})])
        for query in ({'section':'system'},{'section':'exchange','limit':0},
                      {'section':'exchange','limit':101},{}):
            with self.subTest(query=query):
                self.assertEqual(self.session.get(PREFIX+'/history',params=query).status_code,422)
        self.assertEqual(len(self.calls),1)

    def test_care_list_accepted_only_for_care_prices(self):
        value=[{'key':'companion_food','token_price':1,'is_enabled':True}]
        self.response={'ok':True,'changed':True,'live_write':False,
                       'default':{'section':'care_prices','revision':2,'value':value}}
        r=self.session.post(PREFIX+'/save',json=self.body(section='care_prices',value=value))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.calls[0][1]['p_value'],value)
        # Field and product completeness is validated by the SQL RPC.

    def test_bad_request_never_calls_rpc(self):
        for changes in (
            {'p_admin_id':99},{'admin_id':99},{'section':'system'},
            {'expected_revision':True},{'expected_revision':0},{'expected_revision':'1'},
            {'expected_revision':2147483647},{'value':[]},{'value':{}},
            {'value':[{'a':1}]},{'section':'care_prices','value':RATE},
            {'value':{'x':'a'*262145}},
        ):
            with self.subTest(changes=list(changes)):
                r=self.session.post(PREFIX+'/save',json=self.body(**changes))
                self.assertEqual(r.status_code,422,r.text[:200])
        self.assertEqual(self.calls,[])

    def test_require_admin_applies_to_all_routes(self):
        for status in (401,403):
            def deny():
                raise HTTPException(status,'denied')
            self.app.dependency_overrides[ref.require_admin]=deny
            for method,path,kwargs in (
                ('GET','/catalog',{}),('POST','/save',{'json':self.body()}),
                ('GET','/history',{'params':{'section':'exchange'}})):
                with self.subTest(status=status,path=path):
                    r=self.session.request(method,PREFIX+path,**kwargs)
                    self.assertEqual(r.status_code,status)
        self.assertEqual(self.calls,[])

    def test_malformed_responses_fail_closed(self):
        for response in ({'ok':True,'defaults':[]},{'ok':True,'live_write':True,'defaults':[]},
                         {'ok':True,'live_write':False,'defaults':[{}]},
                         {'ok':True,'live_write':False,'defaults':None},
                         {'ok':False,'reason':'internal_secret'},
                         {'ok':True,'live_write':False,'defaults':[
                             {'section':'exchange','revision':1,'value':RATE},
                             {'section':'exchange','revision':1,'value':RATE}]}):
            self.response=response
            with self.subTest(response=response):
                r=self.session.get(PREFIX+'/catalog')
                self.assertEqual(r.status_code,502)
                self.assertNotIn('internal_secret',r.text)
        self.response={'ok':True,'live_write':False,'changed':True,
                       'default':{'section':'exchange','revision':9,'value':RATE}}
        self.assertEqual(self.session.post(PREFIX+'/save',json=self.body()).status_code,502)
        self.response={'ok':True,'live_write':False,'history':[{'section':'growth'}]}
        self.assertEqual(self.session.get(PREFIX+'/history',params={'section':'exchange'}).status_code,502)
