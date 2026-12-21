# tests/test_w10_last7days.py
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch

from schemas.mood import MoodPeriodInsights
from services.last7_days import build_last7_days
from services.mood_service import get_mood_analysis

END = date(2026, 12, 20)


def row(i, stamp, v=0, energy=3, trigger="people"):
    return {"id": i, "date": stamp[:10], "recorded_at": stamp,
            "main_valence": v, "energy": energy, "trigger_type": trigger, "note": "private note"}


CURRENT = [
    row(1,"2026-12-18T14:00:00Z",0,2),
    row(2,"2026-12-20T20:23:00Z",1,4),
    row(3,"2026-12-20T21:36:00Z",-1,3),
]
PREVIOUS = [row(4,"2026-12-07T08:00:00Z",1),row(5,"2026-12-08T08:00:00Z",0),row(6,"2026-12-13T08:00:00Z",-1)]
TRIGGERS = [
    {"mood_id":2,"trigger_type":"people"},
    {"mood_id":2,"trigger_type":"weather"},
    {"mood_id":2,"trigger_type":"weather"},
    {"mood_id":3,"trigger_type":"people"},
    {"mood_id":3,"trigger_type":"work"},
    {"mood_id":999,"trigger_type":"secret"},
]


class Last7EvidenceTests(unittest.TestCase):
    def test_exact_rolling_dates_and_offset(self):
        r = build_last7_days(CURRENT+[row(10,"2026-12-21T00:00:00Z"),row(11,"2026-12-14T06:59:00Z"),row(12,"2026-12-21T07:00:00Z")],PREVIOUS,TRIGGERS,END,-420,True)
        self.assertEqual((r.start_date,r.end_date,r.current_count,r.previous_days),("2026-12-14","2026-12-20",4,3))

    def test_dedup_multi_factor_and_legacy_fallback(self):
        r = build_last7_days(CURRENT,PREVIOUS,TRIGGERS,END,-420,True)
        f={x.code:x for x in r.factors}
        self.assertEqual(set(f),{"people","weather","work"})
        self.assertEqual((f["people"].with_count,f["people"].without_count,f["people"].with_days),(3,0,2))
        self.assertEqual((f["people"].with_min,f["people"].with_max),(2,4))
        self.assertIsNone(f["people"].without_mood)
        self.assertEqual((f["weather"].with_count,f["weather"].with_mood,f["weather"].without_mood),(1,4,2.5))
        self.assertEqual((f["work"].with_mood,f["work"].without_mood),(2,3.5))

    def test_previous_values_and_fail_closed(self):
        r=build_last7_days(CURRENT,PREVIOUS,TRIGGERS,END,-420,True)
        self.assertEqual((r.previous_count,r.previous_days,r.previous_mood,r.previous_energy),(3,3,3,3))
        self.assertAlmostEqual(r.previous_positive_ratio,1/3,places=3)
        r=build_last7_days(CURRENT,[],TRIGGERS,END,-420,False)
        self.assertFalse(r.previous_loaded)
        self.assertIsNone(r.previous_mood)

    def test_no_private_text_or_unrelated_rows(self):
        evidence=build_last7_days(CURRENT,PREVIOUS,TRIGGERS,END,-420,True).model_dump_json()
        self.assertNotIn("private note",evidence)
        self.assertNotIn("secret",evidence)
        self.assertNotIn("mood_id",evidence)

    def test_invalid_timestamp_and_values(self):
        r=build_last7_days([*CURRENT,row(20,"bad"),row(21,"2026-12-20T20:00:00Z",3),row(22,"2026-12-20T20:00:00Z",0,0)],[],[],END,-420,True)
        self.assertEqual(r.current_count,3)

    def test_legacy_serialization_unchanged(self):
        self.assertNotIn("last7_days",MoodPeriodInsights().model_dump())
        self.assertIn("last7_days",MoodPeriodInsights(last7_days=build_last7_days([],[],[],END,0,True)).model_dump())


class FakeQuery:
    def __init__(self, table, db):
        self.table,self.db,self.start,self.end=table,db,None,None
    def select(self,*args): return self
    def eq(self,*args): return self
    def in_(self,*args): return self
    def order(self,*args,**kwargs): return self
    def range(self,*args): return self
    def gte(self,_,value): self.start=value; return self
    def lt(self,_,value): self.end=value; return self
    def execute(self):
        if self.table=="moods":
            def stamp(v): return datetime.fromisoformat(v.replace("Z","+00:00")).replace(tzinfo=None)
            records=[r for r in self.db if stamp(self.start)<=stamp(r["recorded_at"])<stamp(self.end)]
        elif self.table=="mood_triggers": records=TRIGGERS
        elif self.table=="mood_emotion_tags": records=[]
        else: raise AssertionError(self.table)
        return SimpleNamespace(data=records)


class FakeDB:
    def __init__(self, rows): self.rows=rows
    def table(self, name): return FakeQuery(name,self.rows)


class Last7IntegrationTests(unittest.TestCase):
    def test_service_premium_7d_only(self):
        with patch("services.mood_service.datetime", wraps=datetime) as clock:
            clock.utcnow.return_value=datetime(2026,12,20,22)
            for range_key, premium in [("7d",True),("7d",False),("today",True),("30d",True)]:
                r=get_mood_analysis(supabase=FakeDB(CURRENT+PREVIOUS),user_id=1,range_key=range_key,tz_offset_min=-420,include_period_insights=premium)
                evidence=r.periodInsights.last7_days if r.periodInsights else None
                self.assertEqual(evidence is not None,range_key=="7d" and premium)
                if evidence:
                    self.assertEqual((evidence.current_count,evidence.previous_count),(3,3))

    def test_empty_current_preserves_previous_progress(self):
        with patch("services.mood_service.datetime", wraps=datetime) as clock:
            clock.utcnow.return_value=datetime(2026,12,20,22)
            r=get_mood_analysis(supabase=FakeDB(PREVIOUS),user_id=1,range_key="7d",tz_offset_min=-420,include_period_insights=True)
            self.assertEqual(r.points,[])
            self.assertEqual(r.periodInsights.last7_days.previous_days,3)
