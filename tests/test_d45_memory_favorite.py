# tests/test_d45_memory_favorite.py
from types import SimpleNamespace
from unittest import TestCase
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from db.database import get_supabase
from dependencies.auth import get_current_user
from routers.daily_mystery import router

class Query:
    def __init__(self,db):
        self.db=db
        self.filters={}
        self.values=None
        self.not_=self
    def select(self,*args,**kwargs):return self
    def eq(self,key,value):self.filters[key]=value;return self
    def limit(self,*args):return self
    def is_(self,key,value):self.filters["not_null"]=key;return self
    def update(self,values):self.values=values;return self
    def execute(self):
        row=self.db.row
        self.db.calls.append((self.filters.copy(),self.values))
        matches=row and row["id"]==self.filters.get("id") and row["user_id"]==self.filters.get("user_id")
        if self.values is not None and matches and row["completed_at"]:
            row.update(self.values)
        return SimpleNamespace(data=[row.copy()] if matches else [])

class FakeDB:
    def __init__(self):
        self.calls=[]
        self.row={"id":2,"user_id":7,"completed_at":"2026-12-19","storage_path":"private"}
    def table(self,name):
        assert name=="d26_mystery_entries"
        return Query(self)

class TestMemoryFavorite(TestCase):
    def setUp(self):
        self.db=FakeDB();self.uid=7
        app=FastAPI();app.include_router(router,prefix="/daily-mystery")
        app.dependency_overrides[get_supabase]=lambda:self.db
        app.dependency_overrides[get_current_user]=self.auth
        self.client=TestClient(app);self.addCleanup(self.client.close)
    def auth(self):
        if self.uid is None:raise HTTPException(401)
        return {"user_id":self.uid}
    def save(self,payload):
        return self.client.patch("/daily-mystery/2/favorite",json=payload)
    def test_owner_can_save_and_remove(self):
        for value in (True,False):
            self.assertEqual(self.save({"favorite":value}).json(),{"ok":True,"favorite":value})
            self.assertEqual(self.db.row["is_favorite"],value)
            self.assertEqual(self.db.calls[-1],({"id":2,"user_id":7,"not_null":"completed_at"},{"is_favorite":value}))
    def test_other_user_and_unauthenticated_denied(self):
        self.uid=9
        self.assertEqual(self.save({"favorite":True}).status_code,404)
        self.assertNotIn("is_favorite",self.db.row)
        self.uid=None
        self.assertEqual(self.save({"favorite":True}).status_code,401)
    def test_uncompleted_and_invalid_payload_denied(self):
        self.db.row["completed_at"]=None
        self.assertEqual(self.save({"favorite":True}).status_code,409)
        self.assertEqual(self.save({"favorite":"true"}).status_code,422)
        self.assertEqual(self.save({"favorite":True,"user_id":7}).status_code,422)
        self.assertNotIn("is_favorite",self.db.row)
