# tests/test_d42_moment_frames.py
"""Isolated HTTP tests: no Supabase connection, real storage or reward mutations."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from fastapi import FastAPI, HTTPException, Response
from fastapi.testclient import TestClient

from db.database import get_supabase
from dependencies.auth import get_current_user
from routers import moment_frames as mf

OWNER, VISITOR, OTHER = 1, 2, 3
SID = "11111111-1111-4111-8111-111111111111"
BASE = "/world/moment-frames"
HEADERS = {"Cache-Control": "private, no-store"}


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters, self.maximum, self.sort = [], None, None
        self.operation, self.payload = "select", None

    def select(self, *_):
        return self

    def eq(self, key, value):
        self.filters.append(lambda row: row.get(key) == value)
        return self

    def lt(self, key, value):
        self.filters.append(lambda row: row.get(key) < value)
        return self

    def in_(self, key, values):
        self.filters.append(lambda row: row.get(key) in values)
        return self

    def limit(self, n):
        self.maximum = n
        return self

    def order(self, key, desc=False):
        self.sort = (key, desc)
        return self

    def upsert(self, payload, on_conflict):
        assert self.table == mf.TABLE and on_conflict == "owner_id,destination"
        self.operation, self.payload = "upsert", dict(payload)
        return self

    def delete(self):
        assert self.table == mf.TABLE
        self.operation = "delete"
        return self

    def execute(self):
        records = self.db.data[self.table]
        if self.operation == "upsert":
            row = self.payload
            records[:] = [item for item in records if
                          (item["owner_id"], item["destination"]) != (row["owner_id"], row["destination"])]
            records.append(row)
            self.db.writes.append(("upsert", row))
            return SimpleNamespace(data=[row])
        matches = [dict(row) for row in records if all(f(row) for f in self.filters)]
        if self.operation == "delete":
            records[:] = [row for row in records if not all(f(row) for f in self.filters)]
            self.db.writes.append(("delete", self.table))
        if self.sort:
            matches.sort(key=lambda row: row[self.sort[0]], reverse=self.sort[1])
        return SimpleNamespace(data=matches[:self.maximum])


class DB:
    def __init__(self):
        self.viewer = OWNER
        self.allowed_owner = True
        self.allowed_visit = True
        self.blocked = False
        self.friends = True
        self.writes = []
        self.access_calls = []
        self.image_calls = []
        self.visit_calls = []
        self.visit_destination = "airplane"
        self.data = {
            mf.TABLE: [],
            "world_v2_settings": [{"key": "default", "enabled": False}],
            "posts": [
                {"id": 10, "user_id": OWNER, "title": "Mine", "visibility": "public", "is_anon": False},
                {"id": 11, "user_id": OWNER, "title": "Private", "visibility": "private", "is_anon": False},
                {"id": 12, "user_id": OTHER, "title": "Foreign", "visibility": "public", "is_anon": False},
                {"id": 13, "user_id": OWNER, "title": "Anonymous", "visibility": "public", "is_anon": True},
                {"id": 14, "user_id": OWNER, "title": "Text only", "visibility": "public", "is_anon": False},
                {"id": 15, "user_id": OWNER, "title": "Deleted", "visibility": "deleted", "is_anon": False},
            ],
            "post_media": [{"id": n, "post_id": n, "storage_path": "do-not-export.webp"} for n in (10, 11, 12, 13, 15)]
        }

    def table(self, name):
        return Query(self, name)

    def post(self, pid):
        return next(row for row in self.data["posts"] if row["id"] == pid)


class MomentFrameTests(unittest.TestCase):
    def setUp(self):
        self.db = DB()
        app = FastAPI()
        app.include_router(mf.router)
        app.dependency_overrides[get_supabase] = lambda: self.db

        def user():
            if self.db.viewer is None:
                raise HTTPException(401)
            return {"user_id": self.db.viewer}
        app.dependency_overrides[get_current_user] = user

        def check(db, uid, destination):
            if uid != OWNER or not db.allowed_owner or destination != "airplane":
                raise HTTPException(403)
        def access(db, post_id, user):
            db.access_calls.append((post_id, user["user_id"]))
            try:
                post = db.post(post_id)
            except StopIteration:
                raise HTTPException(404) from None
            if post["visibility"] == "deleted":
                raise HTTPException(404)
            if user["user_id"] != post["user_id"] and (
                db.blocked or post["visibility"] == "private" or
                (post["visibility"] == "friends" and not db.friends)
            ):
                raise HTTPException(404)
            return dict(post)

        def visit(response, owner_id, db, user):
            db.visit_calls.append(("legacy", owner_id, user["user_id"]))
            if not db.allowed_visit or owner_id != OWNER or user["user_id"] != VISITOR:
                raise HTTPException(404)
            return {"owner_id": str(OWNER), "destination": db.visit_destination, "decor_state": {"secret": "ignored"}}

        def visit_v2(response, sanctuary_id, owner_id, db, user):
            db.visit_calls.append(("v2", str(sanctuary_id), owner_id))
            if not db.allowed_visit or str(sanctuary_id) != SID or user["user_id"] != VISITOR:
                raise HTTPException(404)
            return {"owner_id": str(owner_id), "sanctuary_id": str(sanctuary_id),
                    "destination": db.visit_destination, "read_only": True}

        def image(post_id, current_user, supabase):
            supabase.image_calls.append((post_id, current_user["user_id"]))
            return Response(b"fixture", media_type="image/webp", headers=HEADERS)

        for name, replacement in (
            ("check_access", check), ("require_post_access", access),
            ("visit_sanctuary", visit), ("get_sanctuary_visit_v2", visit_v2),
            ("get_post_image", image),
        ):
            patcher = patch.object(mf, name, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def put(self, post_id="10"):
        return self.client.put(BASE + "/airplane", json={"post_id": post_id})

    def visit(self, query=""):
        return self.client.get(BASE + "/visit/1/airplane" + query)

    def test_owner_assign_reload_and_repeat(self):
        for _ in range(2):
            r = self.put()
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json(), {"frame": {"post_id": "10"}})
            self.assertEqual(r.headers["cache-control"], "private, no-store")
        self.assertEqual(len(self.db.data[mf.TABLE]), 1)
        self.assertEqual(set(self.db.data[mf.TABLE][0]), {"owner_id", "destination", "post_id"})
        self.assertEqual(self.client.get(BASE + "/airplane").json(), {"frame": {"post_id": "10"}})

    def test_reject_foreign_anon_text_deleted_and_nonexistent(self):
        for post_id in ("12", "13", "14", "15", "999"):
            with self.subTest(post_id=post_id):
                self.assertEqual(self.put(post_id).status_code, 404)
        self.assertFalse(self.db.writes)

    def test_reject_invalid_or_forged_payload(self):
        for raw in (10, "0", "-1", "9223372036854775808", "1.2", "01"):
            self.assertEqual(self.put(raw).status_code, 422)
        r = self.client.put(BASE + "/airplane", json={"post_id": "10", "owner_id": OTHER, "photo_url": "forged"})
        self.assertEqual(r.status_code, 422)
        self.assertFalse(self.db.writes)

    def test_owner_guard_precedes_write_and_read(self):
        self.db.allowed_owner = False
        self.assertEqual(self.put().status_code, 403)
        self.assertEqual(self.client.get(BASE + "/airplane").status_code, 403)
        self.assertEqual(self.client.delete(BASE + "/airplane").status_code, 403)
        self.assertFalse(self.db.writes)

    def test_visitor_cannot_mutate(self):
        self.db.viewer = VISITOR
        self.assertEqual(self.put().status_code, 403)
        self.assertEqual(self.client.delete(BASE + "/airplane").status_code, 403)
        self.assertFalse(self.db.writes)

    def test_no_auth(self):
        self.db.viewer = None
        self.assertEqual(self.client.get(BASE + "/airplane").status_code, 401)

    def test_owner_private_allowed_visitor_hides(self):
        self.assertEqual(self.put("11").status_code, 200)
        self.assertEqual(self.client.get(BASE + "/airplane/image?post_id=11").status_code, 200)
        self.db.viewer = VISITOR
        self.assertEqual(self.visit().json(), {"frame": None})
        self.assertEqual(self.client.get(BASE + "/visit/1/airplane/image?post_id=11").status_code, 404)
        self.assertEqual(self.db.image_calls, [(11, OWNER)])

    def test_legacy_visitor_media_and_no_storage_path(self):
        self.put()
        self.db.viewer = VISITOR
        r = self.visit()
        self.assertEqual(r.json(), {"frame": {"post_id": "10"}})
        self.assertEqual(r.headers["cache-control"], "private, no-store")
        self.assertNotIn("secret", r.text)
        self.assertNotIn("storage", r.text)
        r = self.client.get(BASE + "/visit/1/airplane/image?post_id=10")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "private, no-store")
        self.assertEqual(self.db.image_calls, [(10, VISITOR)])

    def test_permission_changes_hide_existing_frame(self):
        self.put()
        self.db.viewer = VISITOR
        for changes in ({"visibility": "private"}, {"visibility": "deleted"},
                        {"is_anon": True}):
            self.db.post(10).update({"visibility": "public", "is_anon": False, **changes})
            self.assertEqual(self.visit().json(), {"frame": None})
            self.assertEqual(self.client.get(BASE + "/visit/1/airplane/image?post_id=10").status_code, 404)
        self.assertFalse(self.db.image_calls)
        self.assertEqual(len(self.db.data[mf.TABLE]), 1)

    def test_block_and_friendship_changes(self):
        self.put()
        self.db.viewer = VISITOR
        self.db.blocked = True
        self.assertEqual(self.visit().json(), {"frame": None})
        self.db.blocked = False
        self.db.post(10)["visibility"] = "friends"
        self.db.friends = False
        self.assertEqual(self.visit().json(), {"frame": None})
        self.db.friends = True
        self.assertEqual(self.visit().json()["frame"]["post_id"], "10")

    def test_visit_guard_precedes_frame_read(self):
        self.put()
        self.db.viewer = VISITOR
        self.db.allowed_visit = False
        count = len(self.db.access_calls)
        self.assertEqual(self.visit().status_code, 404)
        self.assertEqual(len(self.db.access_calls), count)

    def test_destination_mismatch(self):
        self.put()
        self.db.viewer = VISITOR
        self.db.visit_destination = "barn"
        self.assertEqual(self.visit().status_code, 404)

    def test_v2_guard_requires_exact_sanctuary(self):
        self.put()
        self.db.viewer = VISITOR
        self.db.data["world_v2_settings"][0]["enabled"] = True
        self.assertEqual(self.visit().status_code, 404)
        self.assertEqual(self.visit("?sanctuary_id=" + SID).json(), {"frame": {"post_id": "10"}})
        self.assertEqual(self.db.visit_calls[-1][0], "v2")
        self.assertEqual(self.visit("?sanctuary_id=22222222-2222-4222-8222-222222222222").status_code, 404)

    def test_legacy_rejects_v2_sanctuary_id(self):
        self.put()
        self.db.viewer = VISITOR
        self.assertEqual(self.visit("?sanctuary_id=" + SID).status_code, 404)

    def test_settings_fail_closed(self):
        self.put()
        self.db.viewer = VISITOR
        self.db.data["world_v2_settings"] = []
        self.assertEqual(self.visit().status_code, 503)

    def test_stale_image_id_and_removed_media(self):
        self.put()
        self.assertEqual(self.client.get(BASE + "/airplane/image?post_id=11").status_code, 404)
        self.db.data["post_media"] = []
        self.assertEqual(self.client.get(BASE + "/airplane").json(), {"frame": None})
        self.assertEqual(self.client.get(BASE + "/airplane/image?post_id=10").status_code, 404)
        self.assertFalse(self.db.image_calls)

    def test_clear_idempotent(self):
        self.put()
        for _ in range(2):
            self.assertEqual(self.client.delete(BASE + "/airplane").json(), {"frame": None})
        self.assertEqual(self.client.get(BASE + "/airplane").json(), {"frame": None})

    def test_candidates_only_own_nonanonymous_photos(self):
        r = self.client.get(BASE + "/airplane/candidates")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([item["post_id"] for item in r.json()["items"]], ["11", "10"])
        self.assertIsNone(r.json()["next_before"])
        self.assertNotIn("storage_path", r.text)
        self.assertFalse(self.db.writes)

    def test_candidates_cursor(self):
        for pid in range(20, 70):
            self.db.data["posts"].append({"id": pid, "user_id": OWNER, "title": "x", "visibility": "public", "is_anon": False})
            self.db.data["post_media"].append({"id": pid, "post_id": pid})
        first = self.client.get(BASE + "/airplane/candidates").json()
        second = self.client.get(BASE + "/airplane/candidates?before=" + first["next_before"]).json()
        a = {i["post_id"] for i in first["items"]}
        b = {i["post_id"] for i in second["items"]}
        self.assertEqual(len(a), 40)
        self.assertEqual(len(b), 12)
        self.assertFalse(a & b)

    def test_access_helper_minimal_projection(self):
        with patch.object(mf, "require_post_access", lambda db, pid, user: {"user_id": OWNER}):
            self.assertEqual(self.put().status_code, 200)
            self.db.post(10)["is_anon"] = True
            self.assertEqual(self.client.get(BASE + "/airplane").json(), {"frame": None})

    def test_malformed_stored_reference_fails_closed(self):
        self.db.data[mf.TABLE].append({"owner_id": OWNER, "destination": "airplane", "post_id": True})
        self.assertEqual(self.client.get(BASE + "/airplane").status_code, 503)


if __name__ == "__main__":
    unittest.main()
