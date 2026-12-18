# tests/test_w09_point_calendar_api.py
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

import routers.stats as stats


class Query:
    def __init__(self, db, kind, name, params=None):
        self.db = db
        self.kind = kind
        self.name = name
        self.params = params
        self.filters = []

    def select(self, *args):
        self.filters.append(("select", *args))
        return self

    def eq(self, *args):
        self.filters.append(("eq", *args))
        return self

    def gte(self, *args):
        self.filters.append(("gte", *args))
        return self

    def lt(self, *args):
        self.filters.append(("lt", *args))
        return self

    def execute(self):
        self.db.calls.append((self.kind, self.name, self.params, self.filters))
        data = self.db.results[self.name]
        if isinstance(data, Exception):
            raise data
        return SimpleNamespace(data=deepcopy(data))


class FakeDB:
    def __init__(self):
        self.calls = []
        self.results = {
            "get_daily_activity_point_status_v1": {
                "timezone": "America/New_York",
                "local_date": "2026-11-01",
                "start_at": "2026-11-01T04:00:00+00:00",
                "end_at": "2026-11-02T05:00:00+00:00",
                "daily_points": 170,
                "daily_point_cap": 175,
                "daily_xp_cap": 175,
                "remaining_points": 5,
            },
            "complete_daily_checkin_v1": {
                "ok": True,
                "date": "2026-11-01",
                "reward": {"points_gained": 5, "point_balance": 210, "reason": "granted"},
            },
            "user_stats": [{
                "daily_xp": 85, "daily_xp_date": "2026-11-01",
                "level": 2, "xp": 185, "streak_days": 3, "plan": "free",
            }],
            "action_logs": [{"action_id": 10}, {"action_id": 20}],
            "grant_activity_xp": {"gained_xp": 21, "daily_xp": 21},
        }

    def rpc(self, name, params):
        return Query(self, "rpc", name, params)

    def table(self, name):
        return Query(self, "table", name)


class PointCalendarAPITests(TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.user = {"user_id": 42}
        self.rpc_status = self.db.results["get_daily_activity_point_status_v1"]
        self.patcher = patch.object(stats, "get_supabase", return_value=self.db)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def profile(self, offset=0):
        return stats.get_stats_profile(offset, self.user)

    def test_profile_uses_account_calendar_and_actual_points(self):
        result = self.profile(840)
        self.assertEqual(result["daily_points"], 170)
        self.assertEqual(result["daily_xp"], 85)
        self.assertEqual(result["daily_point_cap"], 175)
        self.assertEqual(result["point_local_date"], "2026-11-01")
        self.assertEqual(result["point_timezone"], "America/New_York")
        self.assertEqual(result["daily_points_remaining"], 5)
        self.assertEqual(self.db.calls[-1][:3], ("rpc", "get_daily_activity_point_status_v1", {"p_user_id": 42}))
        self.assertFalse(any(call[1] == "point_transactions" for call in self.db.calls))

    def test_dynamic_operating_cap_backward_compatible(self):
        self.rpc_status.update(daily_point_cap=200, daily_xp_cap=200, remaining_points=30)
        result = self.profile()
        self.assertEqual(result["daily_xp_cap"], 200)
        self.assertEqual(result["daily_point_cap"], 200)

    def test_old_xp_day_resets_display_only(self):
        self.db.results["user_stats"][0]["daily_xp_date"] = "2026-10-31"
        self.assertEqual(self.profile(-840)["daily_xp"], 0)
        self.assertEqual(self.db.results["user_stats"][0]["daily_xp"], 85)

    def test_historical_overcap_not_hidden(self):
        self.rpc_status.update(daily_points=180, remaining_points=0)
        self.assertEqual(self.profile()["daily_points"], 180)

    def test_invalid_daily_status(self):
        self.rpc_status["remaining_points"] = 175
        with self.assertRaises(HTTPException) as err:
            self.profile()
        self.assertEqual(err.exception.status_code, 503)

    def test_status_rpc_failure_does_not_fabricate_points(self):
        self.db.results["get_daily_activity_point_status_v1"] = RuntimeError("private DB diagnostic")
        with self.assertRaises(HTTPException) as err:
            self.profile()
        self.assertEqual(err.exception.status_code, 503)
        self.assertNotIn("private", err.exception.detail)

    def test_checkin_uses_only_atomic_rpc(self):
        result = stats.daily_checkin(-840, self.user)
        self.assertEqual(result["reward"]["points_gained"], 5)
        self.assertEqual(self.db.calls, [("rpc", "complete_daily_checkin_v1", {"p_user_id": 42}, [])])

    def test_partial_and_zero_checkin_results_preserved(self):
        self.db.results["complete_daily_checkin_v1"]["reward"].update(points_gained=0, reason="daily_point_cap")
        self.assertEqual(stats.daily_checkin(0, self.user)["reward"]["reason"], "daily_point_cap")

    def test_checkin_invalid_response(self):
        self.db.results["complete_daily_checkin_v1"] = {"ok": True, "date": "2026-11-01"}
        with self.assertRaises(HTTPException) as err:
            stats.daily_checkin(0, self.user)
        self.assertEqual(err.exception.status_code, 503)

    def test_completed_actions_use_exclusive_account_day_bounds(self):
        self.assertEqual(stats.get_completed_actions_today(840, self.user), {"actions": [10, 20]})
        filters = self.db.calls[-1][3]
        self.assertIn(("gte", "completed_at", "2026-11-01T04:00:00+00:00"), filters)
        self.assertIn(("lt", "completed_at", "2026-11-02T05:00:00+00:00"), filters)
        self.assertIn(("eq", "user_id", 42), filters)

    def test_completed_actions_failure_not_empty_success(self):
        self.db.results["action_logs"] = RuntimeError("query unavailable")
        with self.assertRaises(HTTPException) as err:
            stats.get_completed_actions_today(0, self.user)
        self.assertEqual(err.exception.status_code, 503)

    def test_legacy_xp_request_server_operating_value(self):
        result = stats.increment_xp(20, "mood", None, 840, self.user)
        self.assertEqual(result["gained_xp"], 21)
        self.assertEqual(self.db.calls[-1][:3], (
            "rpc", "grant_activity_xp",
            {"p_user_id": 42, "p_source": "mood", "p_action_id": None, "p_tz_offset_min": 840},
        ))
