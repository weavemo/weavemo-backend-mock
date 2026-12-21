# tests/test_w12_calendar_month_report.py
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from services.calendar_month_report import read_calendar_month, shift_month, _factors, _next_record

ZONE = ZoneInfo("America/Phoenix")
NOW = datetime(2026, 12, 21, 6, 59, tzinfo=timezone.utc)
MONTH = date(2026, 12, 1)


def mood(id_, stamp, mood, energy, user=7, trigger="people", note=None):
    return dict(id=id_, recorded_at=stamp, main_valence=mood, energy=energy,
                user_id=user, trigger_type=trigger, note=note)


class Query:
    def __init__(self, db, table):
        self.db, self.name, self.filters, self.orders = db, table, [], []
        self.first, self.last = 0, 10000000

    def select(self, fields): self.fields=fields; return self
    def eq(self, k, v): self.filters.append(("eq",k,v)); return self
    def gte(self, k, v): self.filters.append(("gte",k,v)); return self
    def lt(self, k, v): self.filters.append(("lt",k,v)); return self
    def in_(self, k, v): self.filters.append(("in",k,v)); return self
    def order(self,k,**kw): self.orders.append(k); return self
    def range(self,a,b): self.first,self.last=a,b; return self

    def execute(self):
        self.db.calls.append((self.name, self.fields, self.filters))
        if self.name in self.db.fail: raise RuntimeError("unavailable")
        rows=list(self.db.rows[self.name])
        for op,k,v in self.filters:
            if op=="eq": rows=[r for r in rows if r[k]==v]
            elif op=="gte": rows=[r for r in rows if r[k]>=v]
            elif op=="lt": rows=[r for r in rows if r[k]<v]
            else: rows=[r for r in rows if r[k] in v]
        for k in reversed(self.orders): rows.sort(key=lambda r:r[k])
        return SimpleNamespace(data=rows[self.first:self.last+1])


class DB:
    def __init__(self):
        self.calls=[]; self.fail=set()
        self.rows={
            "moods":[
                mood(1,"2026-12-01T06:59:00",0,3), # Nov 30 local
                mood(2,"2026-12-01T07:00:00",-1,2,note="private note"),
                mood(3,"2026-12-01T08:00:00",1,4),
                mood(4,"2026-12-20T21:00:00",0,3),
                mood(5,"2026-12-21T07:00:00",2,5), # future
                mood(6,"2026-12-20T20:00:00",-2,1,user=8),
                mood(7,"2026-11-03T19:00:00",1,4),
                mood(8,"2026-11-25T19:00:00",-2,1),
                mood(9,"2026-10-02T20:00:00",0,3),
                mood(10,"2026-12-18T19:00:00",3,3), # invalid
            ],
            "mood_emotion_tags":[
                dict(mood_id=2,tag_id=1,intensity=4,emotion_tags={"code":"sad"}),
                dict(mood_id=2,tag_id=1,intensity=4,emotion_tags={"code":"sad"}),
                dict(mood_id=3,tag_id=2,intensity=None,emotion_tags={"code":"joy"}),
                dict(mood_id=6,tag_id=3,intensity=5,emotion_tags={"code":"other"}),
            ],
            "mood_triggers":[dict(mood_id=2,trigger_type="work"),dict(mood_id=2,trigger_type="work")],
            "journal_entries":[dict(id=1,user_id=7,type="free",date="2026-12-01"),
                               dict(id=2,user_id=8,type="free",date="2026-12-02"),
                               dict(id=3,user_id=7,type="free",date="2026-12-25")],
        }

    def table(self,name):return Query(self,name)
    def rpc(self,name,params):
        assert name=="d46_read_mood_reflections_v1" and params["p_user_id"]==7
        answer=dict(moodId=2,slot=1,questionKey="private",questionVersion=1,answer="secret text",recordedAt="2026-12-01T07:00:00")
        items=[answer] if params["p_start_utc"]<=answer["recordedAt"]<params["p_end_utc"] else []
        return SimpleNamespace(execute=lambda:SimpleNamespace(data={"totalCount":len(items),"items":items}))


class MonthTests(unittest.TestCase):
    def report(self,db=None,month=MONTH,now=NOW):
        return read_calendar_month(db or DB(),7,month,ZONE,now)

    def test_month_boundary_and_account_scope(self):
        db=DB();report=self.report(db)
        self.assertEqual(report["summary"]["count"],3)
        self.assertEqual(report["summary"]["recorded_days"],2)
        self.assertEqual(report["days"][0]["count"],2)
        self.assertEqual(report["days"][19]["count"],1)
        self.assertTrue(report["days"][20]["future"])
        self.assertIn(("eq","user_id",7),db.calls[0][2])

    def test_calendar_weeks_are_clipped_to_month(self):
        r=self.report()
        self.assertEqual([(w["start"],w["end"]) for w in r["weeks"]],
            [("2026-12-01","2026-12-06"),("2026-12-07","2026-12-13"),
             ("2026-12-14","2026-12-20"),("2026-12-21","2026-12-27"),("2026-12-28","2026-12-31")])
        self.assertEqual(sum(w["count"] for w in r["weeks"]),3)

    def test_current_month_compares_equal_elapsed_days(self):
        r=self.report()
        self.assertEqual(r["comparison"]["end"],"2026-11-20")
        self.assertEqual(r["comparison"]["count"],1)
        self.assertTrue(r["summary"]["partial"])

    def test_completed_month_compares_full_previous_month(self):
        r=self.report(month=date(2026,11,1))
        self.assertEqual(r["comparison"]["end"],"2026-10-31")
        self.assertEqual(r["summary"]["count"],3)
        self.assertFalse(r["summary"]["partial"])

    def test_month_lengths_and_year_transition(self):
        self.assertEqual(shift_month(date(2026,12,1),1),date(2027,1,1))
        r=self.report(month=date(2024,2,1))
        self.assertEqual(len(r["days"]),29)
        self.assertEqual(r["month_end"],"2024-02-29")
        self.assertEqual(len(self.report(month=date(2025,2,1))["days"]),28)

    def test_emotion_counts_intensity_and_owner(self):
        r=self.report()
        self.assertEqual(r["emotions"],[
            dict(code="joy",count=1,intensity_count=0,avg_intensity=None),
            dict(code="sad",count=1,intensity_count=1,avg_intensity=4)])
        self.assertEqual(sum(bin["count"] for bin in r["compass"]),3)

    def test_factor_fallback_and_same_day_improvement(self):
        r=self.report()
        self.assertEqual([(f["code"],f["count"]) for f in r["factors"]],[("people",2),("work",1)])
        self.assertTrue(all(f["comparison"] is None for f in r["factors"]))
        self.assertEqual(r["next_record"],dict(eligible=1,higher=1,same=0,lower=0,days=1))

    def test_only_counts_and_no_private_text(self):
        r=self.report()
        self.assertEqual((r["notes"],r["journal_entries"],r["reflections"]),(1,1,1))
        self.assertNotIn("secret text",str(r));self.assertNotIn("private note",str(r))

    def test_auxiliary_failure_is_unknown(self):
        db=DB();db.fail.add("journal_entries")
        self.assertIsNone(self.report(db)["journal_entries"])

    def test_invalid_month_and_future(self):
        for month in (date(2026,12,2),date(2027,1,1)):
            with self.assertRaisesRegex(ValueError,"invalid_month"):self.report(month=month)

    def test_dst_boundary_is_local(self):
        db=DB()
        db.rows["moods"]=[mood(1,"2026-11-01T03:59:00",0,3),
                          mood(2,"2026-11-01T04:00:00",1,3),
                          mood(3,"2026-12-01T04:59:00",0,3),
                          mood(4,"2026-12-01T05:00:00",1,3)]
        r=read_calendar_month(db,7,date(2026,11,1),ZoneInfo("America/New_York"),NOW)
        self.assertEqual(r["summary"]["count"],2)

    def test_factor_comparison_requires_both_groups_and_distinct_days(self):
        rows=[dict(date=f"2026-12-{i+1:02}",mainValence=1,triggerCodes=["people"],emotionCodes=["joy"]) for i in range(5)]
        rows += [dict(date=f"2026-12-{i+1:02}",mainValence=-1,triggerCodes=["work"],emotionCodes=["sad"]) for i in range(5)]
        self.assertEqual(_factors(rows)[0]["comparison"]["selected"],1)
        self.assertIsNone(_factors(rows[:-1])[0]["comparison"])
        self.assertIsNone(_factors([dict(p,date="2026-12-01") for p in rows])[0]["comparison"])

    def test_next_record_does_not_assume_overnight_recovery(self):
        rows=[dict(date="2026-12-01",mainValence=-1,recordedAt="2026-12-01T12:00:00"),
              dict(date="2026-12-02",mainValence=2,recordedAt="2026-12-02T12:00:00")]
        self.assertEqual(_next_record(rows)["eligible"],0)

    def test_endpoint_guard_and_no_legacy_removal(self):
        src=(Path(__file__).resolve().parents[1]/"routers/mood.py").read_text(encoding="utf-8")
        end=src.split('@router.get("/calendar-month")')[1]
        self.assertIn('feature_allowed(supabase, user_id, "analysis_30day")',end)
        self.assertLess(end.index("feature_allowed("),end.index("result = read_calendar_month("))
        self.assertIn("Depends(get_current_user)",end)
        self.assertIn('"private, no-store"',end)
        self.assertIn('"/analysis"',src)


if __name__=="__main__":unittest.main()
