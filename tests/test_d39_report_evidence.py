# tests/test_d39_report_evidence.py

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from db.database import get_supabase
from dependencies.auth import get_current_user
from routers import admin_notes


REPORT = {
    "id": 17,
    "report_kind": "note",
    "note_id": 22,
    "reporter_id": 101,
    "reported_user_id": 102,
    "reason": "spam",
    "details": "",
    "status": "pending",
    "created_at": "2026-12-17T00:00:00+00:00",
    "reviewed_at": None,
    "reviewed_by": None,
    "note_body_snapshot": None,
    "note_created_at_snapshot": None,
}
BASE = "/admin/note-reports/17"


class Query:
    def __init__(self, db, table):
        self.db = db
        self.table = table
        self.filters = {}

    def select(self, *args, **kwargs):
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def limit(self, *args):
        return self

    def order(self, *args, **kwargs):
        return self

    def execute(self):
        self.db.reads.append((self.table, self.filters))
        if self.table == "app_admins":
            rows = [{"user_id": 77}] if self.db.allowed else []
        elif self.table == "note_reports":
            rows = [self.db.report]
        elif self.table == "friend_notes":
            rows = self.db.old_notes
        else:
            raise AssertionError(self.table)
        return SimpleNamespace(data=rows)


class MockDB:
    def __init__(self):
        self.allowed = True
        self.report = dict(REPORT)
        self.old_notes = [
            {"id": 22, "body": "current note", "created_at": REPORT["created_at"]}
        ]
        self.reads = []
        self.calls = []
        self.reply = {
            "ok": True,
            "report": {
                **REPORT,
                "status": "reviewed",
                "reviewed_at": REPORT["created_at"],
                "reviewed_by": 77,
            },
        }

    def table(self, name):
        return Query(self, name)

    def rpc(self, name, params):
        self.calls.append((name, params))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.reply))


class ReportEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.db = MockDB()
        self.app = FastAPI()
        self.app.include_router(admin_notes.router, prefix="/admin")
        self.app.dependency_overrides[get_supabase] = lambda: self.db
        self.app.dependency_overrides[get_current_user] = lambda: {"user_id": 77}
        self.patcher = patch.object(admin_notes, "get_supabase", lambda: self.db)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.client = TestClient(self.app)

    def test_review_uses_authenticated_admin(self):
        response = self.client.patch(BASE, json={"status": "reviewed"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["reviewed_by"], "77")
        self.assertEqual(self.db.calls, [(
            "weavemo_review_report",
            {"p_admin": 77, "p_report_id": 17, "p_status": "reviewed"},
        )])
        self.assertFalse(any(table == "note_reports" for table, _ in self.db.reads))

    def test_actor_spoof_rejected(self):
        response = self.client.patch(BASE, json={"status": "reviewed", "p_admin": 99})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.db.calls, [])

    def test_non_admin_denied(self):
        self.db.allowed = False
        self.assertEqual(self.client.patch(BASE, json={"status": "reviewed"}).status_code, 403)
        self.assertEqual(self.client.get(BASE).status_code, 403)
        self.assertEqual(self.db.calls, [])

    def test_review_error_mapping(self):
        for error, status in [
            ("invalid_request", 400),
            ("admin_required", 403),
            ("not_found", 404),
            ("already_processed", 409),
            ("unknown", 503),
        ]:
            with self.subTest(error=error):
                self.db.reply = {"error": error}
                self.assertEqual(self.client.patch(BASE, json={"status": "reviewed"}).status_code, status)

    def test_invalid_rpc_response(self):
        for reply in [None, {"ok": True}, {"ok": True, "report": {"id": 18}}]:
            with self.subTest(reply=reply):
                self.db.reply = reply
                self.assertEqual(self.client.patch(BASE, json={"status": "reviewed"}).status_code, 503)

    def test_review_replay_preserves_original_actor(self):
        self.db.reply["report"]["reviewed_by"] = 88
        response = self.client.patch(BASE, json={"status": "reviewed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reviewed_by"], "88")

    def test_legacy_review_replay_has_unknown_actor(self):
        self.db.reply["report"]["reviewed_by"] = None
        response = self.client.patch(BASE, json={"status": "reviewed"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["reviewed_by"])

    def test_new_note_uses_snapshot_only(self):
        self.db.report.update(
            note_body_snapshot="original evidence",
            note_created_at_snapshot=REPORT["created_at"],
        )
        response = self.client.get(BASE)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["note"]["body"], "original evidence")
        self.assertEqual(response.json()["note_evidence_source"], "report_snapshot")
        self.assertFalse(any(table == "friend_notes" for table, _ in self.db.reads))

    def test_legacy_note_identified_and_scoped(self):
        response = self.client.get(BASE)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["note_evidence_source"], "legacy_live")
        self.assertEqual(response.json()["note"]["body"], "current note")
        self.assertIn(("friend_notes", {
            "id": 22, "sender_id": 102, "recipient_id": 101,
        }), self.db.reads)

    def test_missing_legacy_note(self):
        self.db.old_notes.clear()
        response = self.client.get(BASE)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["note_evidence_source"], "unavailable")
        self.assertIsNone(response.json()["note"])

    def test_partial_snapshot_fails_closed(self):
        self.db.report["note_body_snapshot"] = "incomplete"
        self.assertEqual(self.client.get(BASE).status_code, 503)
        self.assertFalse(any(table == "friend_notes" for table, _ in self.db.reads))

    def test_community_snapshot_is_unchanged(self):
        self.db.report.update(
            report_kind="post", post_id=32, note_id=None,
            content_snapshot={"content": "reported post"},
        )
        response = self.client.get(BASE)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["community_content"]["content"], "reported post")
        self.assertIsNone(response.json()["note_evidence_source"])
