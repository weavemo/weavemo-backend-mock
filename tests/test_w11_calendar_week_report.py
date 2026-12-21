# tests/test_w11_calendar_week_report.py
import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from services.calendar_week_report import read_calendar_week, utc_boundary, _reflection_data, _read_all
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from routers import weekly_summaries as api
from db.database import get_supabase
from dependencies.auth import get_current_user

UTC = timezone.utc
NOW = datetime(2026, 12, 21, 6, 59, tzinfo=UTC)
START = date(2026, 12, 14)
ZONE = ZoneInfo("America/Phoenix")


def mood(mid, stamp, valence, energy, user=7, trigger="people"):
    return dict(id=mid, user_id=user, recorded_at=stamp, main_valence=valence, energy=energy, trigger_type=trigger)


class FakeQuery:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.orders = db, table, [], []
        self.lo, self.hi, self.cap = 0, 10**8, None
    def select(self, columns): self.columns=columns; return self
    def eq(self, key, value): self.filters.append(("eq",key,value)); return self
    def gte(self, key, value): self.filters.append(("gte",key,value)); return self
    def lt(self, key, value): self.filters.append(("lt",key,value)); return self
    def in_(self, key, value): self.filters.append(("in",key,value)); return self
    def order(self,key,**kwargs): self.orders.append((key,kwargs.get("desc",False))); return self
    def range(self, lo, hi): self.lo,self.hi=lo,hi; return self
    def limit(self, cap): self.cap=cap; return self
    def execute(self):
        self.db.calls.append((self.table,self.columns,self.filters))
        if self.table in self.db.fail:
            raise RuntimeError("private")
        rows=list(self.db.rows[self.table])
        for op,k,v in self.filters:
            if op=="eq": rows=[r for r in rows if r[k]==v]
            elif op=="gte": rows=[r for r in rows if r[k]>=v]
            elif op=="lt": rows=[r for r in rows if r[k]<v]
            else: rows=[r for r in rows if r[k] in v]
        for key,desc in reversed(self.orders):
            rows.sort(key=lambda r:r[key],reverse=desc)
        rows=rows[self.lo:self.hi+1]
        return SimpleNamespace(data=rows[:self.cap] if self.cap is not None else rows)


class DB:
    def __init__(self):
        self.calls=[];self.rpc_calls=[];self.fail=set()
        self.rows={
            "moods":[
                mood(1,"2026-12-18T19:00:00",0,2),
                mood(2,"2026-12-20T20:23:00",2,4),
                mood(3,"2026-12-20T21:36:00",-1,3),
                mood(4,"2026-12-14T06:59:00",0,4), # previous Sunday local
                mood(5,"2026-12-21T07:00:00",2,5), # next Monday local
                mood(6,"2026-12-18T19:00:00",-2,1,8),
                mood(7,"2026-12-15T19:00:00",8,1),
                mood(8,"2026-12-20T20:00:00",0,3,trigger=None),
            ],
            "mood_emotion_tags":[{"mood_id":2,"tag_id":1,"emotion_tags":{"code":"joy"}},
                {"mood_id":2,"tag_id":1,"emotion_tags":{"code":"joy"}},
                {"mood_id":3,"tag_id":2,"emotion_tags":{"code":"sad"}},
                {"mood_id":6,"tag_id":3,"emotion_tags":{"code":"other"}}],
            "mood_triggers":[{"mood_id":2,"trigger_type":"people"},
                {"mood_id":2,"trigger_type":"weather"},{"mood_id":2,"trigger_type":"weather"},
                {"mood_id":3,"trigger_type":"people"},{"mood_id":3,"trigger_type":"work"}],
            "journal_entries":[{"id":1,"user_id":7,"type":"free","date":"2026-12-18","content":"private diary"},
                {"id":2,"user_id":7,"type":"reflection","date":"2026-12-14","content":"my week"},
                {"id":3,"user_id":8,"type":"free","date":"2026-12-18","content":"other owner"}]
        }
    def table(self,table): return FakeQuery(self,table)
    def rpc(self,name,params):
        self.rpc_calls.append((name,params))
        if name in self.fail: raise RuntimeError("private")
        if name!="d46_read_mood_reflections_v1": raise AssertionError(name)
        answer=dict(moodId=3,slot=1,questionKey="reflection_midday_1",questionVersion=1,answer="relationship development",recordedAt="2026-12-20T21:36:00")
        items=[answer] if params["p_start_utc"]<=answer["recordedAt"]<params["p_end_utc"] else []
        return SimpleNamespace(execute=lambda:SimpleNamespace(data={"totalCount":len(items),"items":items}))


class CalendarWeekTests(unittest.TestCase):
    def report(self,premium=True,db=None):
        return read_calendar_week(db or DB(),7,START,ZONE,premium,NOW)
    def test_local_monday_window_and_future_exclusion(self):
        r=self.report()
        self.assertEqual([p["moodId"] for p in r["detail"]["points"]],[1,8,2,3])
        self.assertEqual(r["week_end"],"2026-12-20")
        self.assertEqual(r["summary"]["recorded_days"],2)
        self.assertEqual(r["summary"]["days"][6]["count"],3)
        self.assertEqual(r["summary"]["avg_valence"],.25)
    def test_fresh_read_and_no_cached_summary_or_writes(self):
        db=DB()
        self.assertEqual(self.report(db=db)["summary"]["count"],4)
        db.rows["moods"].append(mood(9,"2026-12-19T19:00:00",1,2))
        self.assertEqual(self.report(db=db)["summary"]["count"],5)
        self.assertNotIn("weekly_summaries", {c[0] for c in db.calls})
    def test_free_summary_excludes_detail_and_trigger_queries(self):
        db=DB(); r=self.report(False,db)
        self.assertNotIn("detail",r)
        self.assertEqual(r["summary"]["count"],4)
        self.assertEqual(r["emotions"],[{"code":"joy","count":1},{"code":"sad","count":1}])
        self.assertNotIn("mood_triggers",{c[0] for c in db.calls})
        self.assertIn(("gte","recorded_at","2026-12-14T07:00:00"),db.calls[0][2])
    def test_relations_deduplicated_and_legacy_factor(self):
        points={p["moodId"]:p for p in self.report()["detail"]["points"]}
        self.assertEqual(points[2]["triggerCodes"],["people","weather"])
        self.assertEqual(points[2]["emotionCodes"],["joy"])
        self.assertEqual(points[1]["triggerCodes"],["people"])
        self.assertEqual(points[8]["triggerCodes"],[])
    def test_4_week_trend_gaps_and_recorded_days(self):
        rows=self.report()["detail"]["trend"]
        self.assertEqual([x["week_start"] for x in rows],["2026-11-23","2026-11-30","2026-12-07","2026-12-14"])
        self.assertIsNone(rows[0]["avg_valence"])
        self.assertEqual(rows[2]["count"],1)
        self.assertEqual(rows[3]["recorded_days"],2)
    def test_private_reflections_and_actual_journal_count(self):
        db=DB(); r=self.report(db=db)
        self.assertEqual(r["journal_entries"],1)
        self.assertEqual(r["weekly_reflection"],{"content":"my week"})
        self.assertEqual(r["reflections"]["items"][0]["answer"],"relationship development")
        self.assertEqual(db.rpc_calls[0][1]["p_user_id"],7)
        self.assertNotIn("other owner",str(r))
        self.assertNotIn("private diary",str(r))
    def test_auxiliary_failure_not_fabricated_zero(self):
        db=DB();db.fail={"journal_entries","d46_read_mood_reflections_v1"}
        r=self.report(db=db)
        self.assertIsNone(r["journal_entries"])
        self.assertIsNone(r["reflections"])
        self.assertFalse(r["weekly_reflection_loaded"])
        self.assertEqual(r["summary"]["count"],4)
    def test_dst_bounds_are_calendar_local(self):
        ny=ZoneInfo("America/New_York")
        self.assertEqual((utc_boundary(date(2026,3,9),ny)-utc_boundary(date(2026,3,2),ny)).total_seconds(),167*3600)
        self.assertEqual((utc_boundary(date(2026,11,2),ny)-utc_boundary(date(2026,10,26),ny)).total_seconds(),169*3600)
        db=DB()
        _reflection_data(db,7,utc_boundary(date(2026,10,26),ny),utc_boundary(date(2026,11,2),ny),[])
        self.assertEqual(len(db.rpc_calls),2)
        self.assertEqual(db.rpc_calls[0][1]["p_end_utc"],db.rpc_calls[1][1]["p_start_utc"])
    def test_future_or_non_monday_rejected(self):
        for start in (date(2026,12,15),date(2026,12,21)):
            with self.assertRaisesRegex(ValueError,"invalid_week"):
                read_calendar_week(DB(),7,start,ZONE,True,NOW)
    def test_pagination_does_not_truncate(self):
        db=DB();db.rows["moods"]=[mood(i,"2026-12-18T19:00:00",0,3) for i in range(1,1120)]
        rows=_read_all(lambda:db.table("moods").select("id").order("id"))
        self.assertEqual(len(rows),1119)
    def test_empty_is_null_not_neutral(self):
        db=DB();db.rows["moods"]=[]
        r=self.report(db=db)
        self.assertIsNone(r["summary"]["avg_valence"])
        self.assertEqual(r["summary"]["count"],0)
        self.assertEqual(r["detail"]["points"],[])


class CalendarWeekRouteTests(unittest.TestCase):
    def setUp(self):
        self.db=DB()
        app=FastAPI()
        app.include_router(api.router)
        app.dependency_overrides[get_supabase]=lambda:self.db
        app.dependency_overrides[get_current_user]=lambda:{"user_id":7}
        self.app=app;self.client=TestClient(app)
    def test_authenticated_owner_and_no_store(self):
        with patch.object(api,"feature_allowed",return_value=False) as allow, patch.object(api,"read_calendar_week",side_effect=lambda db,uid,start,zone,premium:read_calendar_week(db,uid,start,zone,premium,NOW)):
            res=self.client.get("/weekly-summaries/report",params={"week_start":START.isoformat(),"time_zone":ZONE.key,"user_id":8})
        self.assertEqual(res.status_code,200)
        self.assertEqual(res.headers["cache-control"],"private, no-store")
        allow.assert_called_once_with(self.db,7,"weekly_detail")
        self.assertNotIn("detail",res.json())
    def test_invalid_zone_rejected(self):
        res=self.client.get("/weekly-summaries/report",params={"week_start":START.isoformat(),"time_zone":"Not/AZone"})
        self.assertEqual(res.status_code,422)
    def test_auth_failure(self):
        def denied(): raise HTTPException(401,"Unauthenticated")
        self.app.dependency_overrides[get_current_user]=denied
        self.assertEqual(self.client.get("/weekly-summaries/report",params={"week_start":START.isoformat(),"time_zone":ZONE.key}).status_code,401)
        self.assertEqual(self.db.calls,[])
