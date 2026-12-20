# tests/test_d43_product_analytics.py
"""In-process analytics contract tests: no network, production DB or rewards."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from db.database import get_supabase
from dependencies.auth import get_current_user
from dependencies.admin import require_admin
from routers import product_analytics as analytics


class FakeDB:
    def __init__(self):
        self.calls = []
        self.result = {"ok": True, "recorded": True}
        self.error = False

    def rpc(self, name, args):
        self.calls.append((name, args))
        if self.error:
            raise RuntimeError("secret upstream detail")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.result))


def metric_fixture(start, end):
    counts = {name: {"events": 0, "users": 0} for name in analytics.EVENTS}
    days = []
    for offset in range((end - start).days + 1):
        days.append({
            "day": (start + timedelta(days=offset)).isoformat(),
            "dau": 0, "events": {name: dict(value) for name, value in counts.items()},
        })
    return {
        "ok": True, "start_day": start.isoformat(), "end_day": end.isoformat(),
        "timezone": "UTC", "active_users": 0, "days": days, "totals": counts,
        "signup_cohort": {
            "signed_up": 0, "mood_users": 0, "world_users": 0, "post_users": 0,
            "friend_users": 0, "returned_later_users": 0,
        },
        "egg_funnel": {"created": 0, "hatched": 0, "cared": 0},
    }


class TestProductAnalytics(TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.user = {"user_id": 7, "email": "not-exported@example.invalid"}
        self.admin = False
        self.app = FastAPI()
        self.app.include_router(analytics.router)
        self.app.dependency_overrides[get_supabase] = lambda: self.db
        self.app.dependency_overrides[get_current_user] = self.auth_user
        self.app.dependency_overrides[require_admin] = self.auth_admin
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.today = datetime.now(timezone.utc).date()

    def auth_user(self):
        if self.user is None:
            raise HTTPException(401)
        return self.user

    def auth_admin(self):
        if not self.admin:
            raise HTTPException(403)
        return self.auth_user()

    def ui(self, body):
        return self.client.post("/analytics/events", json=body)

    def metrics(self, **kwargs):
        return self.client.get("/admin/analytics/metrics", params=kwargs)

    def test_all_ui_events_use_authenticated_actor_only(self):
        for event in ("return", "world", "egg_tapped", "egg_cracked"):
            with self.subTest(event=event):
                response = self.ui({"event": event})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"ok": True, "recorded": True})
                self.assertEqual(response.headers["cache-control"], "private, no-store")
                self.assertEqual(self.db.calls[-1], (
                    "d43_record_ui_event_v1", {"p_user_id": 7, "p_event_name": event}
                ))

    def test_replay_acknowledgment_is_success(self):
        self.db.result = {"ok": True, "recorded": False}
        self.assertEqual(self.ui({"event": "world"}).json(), self.db.result)

    def test_client_cannot_submit_server_events_or_extra_fields(self):
        for body in (
            {"event": "signup"}, {"event": "item_purchased"}, {"event": "egg_hatched"},
            {"event": "world", "user_id": 1}, {"event": "world", "photo_url": "private"},
            {"event": "world", "note": "private"}, {"event": ["return"]}, {},
        ):
            self.assertEqual(self.ui(body).status_code, 422)
        self.assertEqual(self.db.calls, [])

    def test_unauthenticated_no_call(self):
        self.user = None
        self.assertEqual(self.ui({"event": "return"}).status_code, 401)
        self.assertEqual(self.db.calls, [])

    def test_invalid_identity_no_call(self):
        for value in (True, "7", 0, -1, 2**63):
            self.user = {"user_id": value}
            self.assertEqual(self.ui({"event": "return"}).status_code, 401)
        self.assertEqual(self.db.calls, [])

    def test_bad_response_or_failure_is_generic(self):
        for result in (
            {"ok": True, "recorded": "yes"}, {"ok": 1, "recorded": True},
            {"ok": True, "recorded": True, "secret": "server data"}, None,
        ):
            self.db.result = result
            response = self.ui({"event": "return"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {"detail": "Analytics unavailable"})
        self.db.error = True
        self.assertEqual(self.ui({"event": "return"}).json(), {"detail": "Analytics unavailable"})

    def test_metrics_requires_admin(self):
        self.assertEqual(self.metrics().status_code, 403)
        self.assertEqual(self.db.calls, [])

    def test_admin_default_range_and_only_aggregate_rpc(self):
        self.admin = True
        start = self.today - timedelta(days=6)
        self.db.result = metric_fixture(start, self.today)
        response = self.metrics()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), self.db.result)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(self.db.calls, [(
            "d43_admin_metrics_v1",
            {"p_start_day": start.isoformat(), "p_end_day": self.today.isoformat()}
        )])

    def test_inclusive_single_day(self):
        self.admin = True
        self.db.result = metric_fixture(self.today, self.today)
        response = self.metrics(start_day=self.today.isoformat(), end_day=self.today.isoformat())
        self.assertEqual(response.status_code, 200)

    def test_invalid_range_no_database_query(self):
        self.admin = True
        for args in (
            {"start_day": "1900-01-01"},
            {"start_day": (self.today-timedelta(days=31)).isoformat()},
            {"end_day": (self.today+timedelta(days=1)).isoformat()},
            {"start_day": self.today.isoformat(), "end_day": (self.today-timedelta(days=1)).isoformat()},
            {"end_day": "0001-01-01"}, {"end_day": "not-a-date"},
        ):
            self.assertEqual(self.metrics(**args).status_code, 422)
        self.assertEqual(self.db.calls, [])

    def test_bad_aggregate_response_cannot_expose_raw_data(self):
        self.admin = True
        start = self.today - timedelta(days=6)
        for field in ("raw_users", "photo_url", "description"):
            self.db.result = metric_fixture(start, self.today)
            self.db.result["days"][0][field] = "not for client"
            self.assertEqual(self.metrics().status_code, 503)

    def test_reject_malformed_metrics(self):
        self.admin = True
        start = self.today - timedelta(days=6)
        for case in ("dau", "funnel", "missing", "total", "count"):
            self.db.result = metric_fixture(start, self.today)
            if case == "dau":
                self.db.result["days"][0]["dau"] = 1
            elif case == "funnel":
                self.db.result["egg_funnel"]["cared"] = 1
            elif case == "missing":
                del self.db.result["totals"]["mood"]
            elif case == "total":
                self.db.result["totals"]["post"]["events"] = 1
            else:
                self.db.result["totals"]["post"]["users"] = "0"
            self.assertEqual(self.metrics().status_code, 503, case)

    def test_sql_only_mutates_analytics_tables(self):
        import re
        sql = (Path(__file__).resolve().parents[1] / "sql" / "D43-01-product-analytics.sql").read_text(encoding="utf-8")
        writes = set(re.findall(r"(?:INSERT INTO|UPDATE|DELETE FROM)\s+public\.(\w+)", sql, re.I))
        self.assertEqual(writes, {"d43_ui_events", "d43_retention_state"})
        self.assertIn("ON CONFLICT (user_id, event_day, event_name) DO NOTHING", sql)
        self.assertIn("ROLLBACK TO SAVEPOINT d43_smoke", sql)
        self.assertIn("event_day < v_day - 89", sql)
