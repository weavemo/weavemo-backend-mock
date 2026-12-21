# tests/test_w12_month_patterns.py
"""Monthly descriptive analytics: real counts, sparse data and boundaries."""
import unittest
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from services.month_pattern_metrics import (
    baseline, emotion_pairs, halves, low_episodes, pleasant, rhythm_groups, variability,
)
from services.calendar_month_report import read_calendar_month
from test_w12_calendar_month_report import DB, MONTH, NOW, ZONE, mood


def p(i, day, time="12:00", v=0, e=3, codes=(), factors=()):
    return {"moodId": i, "date": day, "recordedAt": f"{day}T{time}:00+00:00",
            "mainValence": v, "energy": e, "emotionCodes": list(codes), "triggerCodes": list(factors)}


class MonthPatternTests(unittest.TestCase):
    def test_six_month_history_and_previous_period_with_tags(self):
        db=DB()
        db.rows["moods"] += [mood(20,"2026-07-03T20:00:00",1,4),mood(21,"2026-06-30T20:00:00",2,5)]
        db.rows["mood_emotion_tags"] += [dict(mood_id=7,tag_id=1,intensity=3,emotion_tags={"code":"calm"}),
                                       dict(mood_id=8,tag_id=1,intensity=3,emotion_tags={"code":"sad"})]
        r=read_calendar_month(db,7,MONTH,ZONE,NOW)
        self.assertEqual(len(r["trend"]),6)
        self.assertEqual(r["trend"][0]["start"],"2026-07-01")
        self.assertEqual(r["trend"][0]["count"],1)
        self.assertEqual(r["patterns"]["prior_emotions"],[{"code":"calm","count":1}])
        self.assertEqual(r["patterns"]["prior_pleasant"],{"pleasant":1,"total":1})
        self.assertEqual(r["patterns"]["pleasant"],{"pleasant":1,"total":2})
        self.assertEqual(sum(b["count"] for b in r["patterns"]["prior_compass"]),r["comparison"]["count"])

    def test_every_day_and_week_evidence_is_owned_and_counted(self):
        r=read_calendar_month(DB(),7,MONTH,ZONE,NOW)
        x=r["patterns"]
        self.assertEqual([d["date"] for d in x["day_details"]],["2026-12-01","2026-12-20"])
        self.assertEqual(x["day_details"][0]["emotions"],[{"code":"joy","count":1},{"code":"sad","count":1}])
        self.assertEqual(x["day_details"][0]["factors"],[{"code":"people","count":1},{"code":"work","count":1}])
        self.assertEqual(sum(w["pleasant"]["total"] for w in x["week_details"]),2)
        self.assertEqual(x["factor_recorded"],3)
        self.assertNotIn("private note",str(x))
        self.assertNotIn("secret text",str(x))

    def test_rhythms_use_local_clock_and_distinct_days(self):
        # 04:30 in New York on Dec 2, 12:00 on Dec 2, 12:30 on Dec 2.
        rows=[p(1,"2026-12-02","09:30"),p(2,"2026-12-02","17:00"),p(3,"2026-12-02","17:30")]
        r=rhythm_groups(rows,ZoneInfo("America/New_York"))
        self.assertEqual([x["count"] for x in r["periods"]],[0,2,0,1])
        self.assertEqual(r["periods"][1]["days"],1)
        self.assertEqual(r["weekdays"][2]["count"],3)

    def test_pair_deduplication_and_same_checkin_factor_context(self):
        rows=[p(1,"2026-12-01",codes=["joy","sad","joy"],factors=["people","people"]),
              p(2,"2026-12-02",codes=["sad","joy"],factors=["people","work"]),
              p(3,"2026-12-02",codes=["joy"],factors=["sleep"])]
        pair=emotion_pairs(rows)[0]
        self.assertEqual(pair,{"codes":["joy","sad"],"count":2,"days":2,
                               "factors":[{"code":"people","count":2},{"code":"work","count":1}]})
        self.assertEqual(pleasant(rows),{"pleasant":3,"total":5})

    def test_unclassified_tags_not_assigned_polarity(self):
        self.assertEqual(pleasant([p(1,"2026-12-01",codes=["other","joy"])]),{"pleasant":1,"total":1})

    def test_halves_preserve_counts_and_distinct_days(self):
        v=halves([p(1,"2026-12-15"),p(2,"2026-12-15"),p(3,"2026-12-16",v=1,e=5)])
        self.assertEqual(v["first"],[{"valence":0,"energy":3,"count":2}])
        self.assertEqual(v["second"],[{"valence":1,"energy":5,"count":1}])
        self.assertEqual((v["first_days"],v["second_days"]),(1,1))

    def test_low_episode_not_double_counted_or_assumed_resolved(self):
        rows=[p(1,"2026-12-01",v=-2,factors=["work"]),p(2,"2026-12-02",v=-1,factors=["work"]),
              p(3,"2026-12-03",v=0),p(4,"2026-12-05",v=-1),p(5,"2026-12-05","18:00",v=1),
              p(6,"2026-12-07",v=-1,factors=["sleep"])]
        r=low_episodes(rows)
        self.assertEqual((r["low_count"],r["episode_count"],r["closed"]),(4,3,2))
        self.assertEqual(r["median_hours"],27)
        self.assertIsNone(r["episodes"][-1]["end"])
        self.assertEqual(r["factors"],[{"code":"work","count":2},{"code":"sleep","count":1}])

    def test_identical_timestamps_do_not_infer_improvement(self):
        r=low_episodes([p(1,"2026-12-01",v=-1),p(2,"2026-12-01",v=2)])
        self.assertEqual(r["closed"],0)
        self.assertIsNone(r["median_hours"])

    def test_swing_requires_three_consecutive_calendar_pairs(self):
        rows=[p(1,"2026-12-01",v=-1),p(2,"2026-12-02",v=1),
              p(3,"2026-12-04",v=0),p(4,"2026-12-05",v=-1),p(5,"2026-12-06",v=0)]
        self.assertEqual(variability(rows),{"pairs":3,"mean":1.333333})
        self.assertEqual(variability(rows[:-1]),{"pairs":2,"mean":None})

    def test_baseline_minimum_and_daily_weight(self):
        rows=[p(i,f"2026-11-{i:02}",v=0 if i<14 else 2) for i in range(1,15)]
        self.assertIsNone(baseline(rows[:-1])["mean"])
        result=baseline(rows+[p(30,"2026-11-14",v=2)])
        self.assertEqual(result["days"],14)
        self.assertAlmostEqual(result["mean"],3+2/14,places=5)
        self.assertEqual((result["low"],result["high"]),(3,3))

    def test_no_cross_month_future_low_resolution(self):
        db=DB()
        db.rows["moods"]=[mood(1,"2026-11-30T20:00:00",-1,2),mood(2,"2026-12-01T20:00:00",1,4)]
        db.rows["mood_emotion_tags"]=[]; db.rows["mood_triggers"]=[]
        r=read_calendar_month(db,7,date(2026,11,1),ZONE,datetime(2026,12,21,tzinfo=timezone.utc))
        self.assertEqual(r["patterns"]["low"]["closed"],0)
        self.assertEqual(r["patterns"]["low"]["episode_count"],1)


if __name__=="__main__":
    unittest.main()
