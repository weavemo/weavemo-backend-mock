# tests/test_d39_community_privacy.py
"""HTTP regression tests with a strictly read-only fake Supabase dependency."""
import re
import unittest
from datetime import date
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from db.database import get_supabase
from dependencies.auth import get_current_user
from routers import comments, post_media, posts


class ReadQuery:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters = []
        self.maximum = None

    def select(self, *args, **kwargs):
        return self

    def eq(self, key, value):
        self.filters.append(lambda row: row.get(key) == value)
        return self

    def in_(self, key, values):
        self.filters.append(lambda row: row.get(key) in values)
        return self

    def or_(self, expression):
        pairs = re.findall(r"and\(blocker_id\.eq\.(\d+),blocked_id\.eq\.(\d+)\)", expression)
        if not pairs:
            raise AssertionError("Unexpected filter: " + expression)
        allowed = {(int(a), int(b)) for a, b in pairs}
        self.filters.append(lambda row: (row["blocker_id"], row["blocked_id"]) in allowed)
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, n):
        self.maximum = n
        return self

    def execute(self):
        self.db.reads.append(self.table)
        rows = [dict(row) for row in self.db.rows[self.table] if all(f(row) for f in self.filters)]
        return SimpleNamespace(data=rows[:self.maximum], count=len(rows))

    def _deny_write(self, *args, **kwargs):
        raise AssertionError("Unexpected DB mutation: " + self.table)

    insert = update = delete = upsert = _deny_write


class FakeDB:
    def __init__(self):
        self.viewer = 2
        self.reads = []
        self.downloads = []
        self.rpc_calls = []
        self.rows = {
            "posts": [{
                "id": 10, "user_id": 1, "title": "Test", "content": "Hello",
                "is_anon": True, "visibility": "public", "category": "share",
                "created_at": "2026-12-17T10:00:00Z", "_author_name": "secret-name",
                "_author_avatar_url": "https://example.invalid/secret-avatar",
            }],
            "comments": [
                {"id": i, "post_id": 10, "user_id": uid, "is_anon": anon,
                 "content": content, "created_at": "2026-12-17T10:00:00Z"}
                for i, uid, anon, content in [
                    (21, 3, True, "Anonymous"), (22, 1, False, "Public"),
                    (23, 4, False, "Blocked"), (24, 1, False, "[deleted]"),
                ]
            ],
            "users": [
                {"id": uid, "nickname": f"person-{uid}",
                 "profile_image_url": f"https://example.invalid/{uid}",
                 "email": "private@example.invalid"}
                for uid in range(1, 5)
            ],
            "post_views": [
                {"id": uid, "user_id": uid, "post_id": 10,
                 "viewed_on": date.today().isoformat()} for uid in (1, 2)
            ],
            "post_likes": [],
            "post_media": [{"id": 1, "post_id": 10, "storage_path": "10/private.webp", "mime_type": "image/webp"}],
            "user_blocks": [],
            "friendships": [],
            "user_hidden_content": [],
        }
        self.storage = self

    def table(self, name):
        return ReadQuery(self, name)

    def from_(self, bucket):
        assert bucket == "post-media"
        return self

    def download(self, path):
        self.downloads.append(path)
        return b"fixture image"

    def rpc(self, name, args):
        self.rpc_calls.append(args)
        if name == "d40_community_interaction_v1":
            # This read-only fixture already contains today's view.
            assert args["p_action"] == "view"
            assert args["p_actor"] == self.viewer
            assert args["p_viewed_on"] == date.today().isoformat()
            post = dict(self.rows["posts"][0])
            post["view_count"] = post.get("view_count", 0)
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={
                "post_id": str(args["p_post_id"]), "post": post, "liked": False,
            }))
        assert name == "get_community_feed_page"
        # Feed SQL is tested separately in D39-04A. Here we test HTTP projection.
        return SimpleNamespace(execute=lambda: SimpleNamespace(
            data={"items": [dict(self.rows["posts"][0])], "nextCursor": None}
        ))


class CommunityPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        app = FastAPI()
        for router in (posts.router, comments.router, post_media.router):
            app.include_router(router, prefix="/posts")

        def viewer():
            if self.db.viewer is None:
                raise HTTPException(status_code=401, detail="Not authenticated")
            return {"user_id": self.db.viewer, "plan": "premium"}

        app.dependency_overrides[get_current_user] = viewer
        app.dependency_overrides[get_supabase] = lambda: self.db
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def assert_anonymous(self, item):
        self.assertTrue(item["isAnonymous"])
        self.assertEqual(item["authorDisplayName"], "익명")
        self.assertIsNone(item["authorUserId"])
        self.assertIsNone(item["authorAvatarUrl"])
        self.assertNotIn("user_id", item)
        self.assertNotIn("_author_name", item)
        self.assertNotIn("_author_avatar_url", item)

    def assert_not_cached(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")

    def test_anonymous_feed_projection_and_no_store(self):
        r = self.client.get("/posts?feed=public")
        self.assert_not_cached(r)
        item = r.json()["items"][0]
        self.assert_anonymous(item)
        self.assertEqual(self.db.rpc_calls[0]["p_user_id"], 2)
        self.assertNotIn("secret-name", r.text)

    def test_anonymous_detail_projection_and_no_store(self):
        r = self.client.get("/posts/10")
        self.assert_not_cached(r)
        self.assert_anonymous(r.json())
        self.assertEqual(r.json()["content"], "Hello")
        self.assertNotIn("users", self.db.reads)

    def test_anonymous_and_blocked_comment_projection_and_no_store(self):
        for blocker, blocked in ((2, 4), (4, 2)):
            with self.subTest(blocker=blocker):
                self.db.rows["user_blocks"] = [{"id": 1, "blocker_id": blocker, "blocked_id": blocked}]
                r = self.client.get("/posts/10/comments")
                self.assert_not_cached(r)
                items = {item["id"]: item for item in r.json()["items"]}
                self.assertEqual(set(items), {21, 22, 24})
                self.assert_anonymous(items[21])
                self.assertEqual(items[22]["authorUserId"], "1")
                self.assertIsNone(items[24]["authorUserId"])
                self.assertIsNone(items[24]["authorAvatarUrl"])
                self.assertNotIn("private@example.invalid", r.text)

    def test_denied_post_access_before_comments_media_or_likes(self):
        for visibility, blocked in (
            ("private", None), ("friends", None), ("deleted", None),
            ("public", (2, 1)), ("public", (1, 2)),
        ):
            with self.subTest(visibility=visibility, blocked=blocked):
                self.db.rows["posts"][0]["visibility"] = visibility
                self.db.rows["user_blocks"] = (
                    [{"id": 1, "blocker_id": blocked[0], "blocked_id": blocked[1]}] if blocked else []
                )
                self.db.reads.clear()
                for method, path in (
                    ("GET", "/posts/10"), ("GET", "/posts/10/comments"),
                    ("GET", "/posts/10/media"), ("POST", "/posts/10/like"),
                    ("DELETE", "/posts/10/like"),
                ):
                    r = self.client.request(method, path)
                    self.assertEqual(r.status_code, 404, r.text)
                    self.assertEqual(r.json()["detail"], "Post not found")
                self.assertTrue(set(self.db.reads) <= {"posts", "user_blocks", "friendships"})
                self.assertEqual(self.db.downloads, [])

    def test_friend_access_revalidated_after_friendship_removed(self):
        self.db.rows["posts"][0]["visibility"] = "friends"
        self.db.rows["friendships"] = [{"id": 1, "user_low_id": 1, "user_high_id": 2, "status": "accepted"}]
        self.assert_not_cached(self.client.get("/posts/10"))
        r = self.client.get("/posts/10/media")
        self.assert_not_cached(r)
        self.assertEqual(r.headers["content-type"], "image/webp")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(r.content, b"fixture image")
        self.db.rows["friendships"].clear()
        for path in ("/posts/10", "/posts/10/comments", "/posts/10/media"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.db.downloads, ["10/private.webp"])

    def test_visibility_change_rechecked_on_next_access(self):
        for path in ("/posts/10", "/posts/10/comments", "/posts/10/media"):
            self.assert_not_cached(self.client.get(path))
        self.db.rows["posts"][0]["visibility"] = "private"
        for path in ("/posts/10", "/posts/10/comments", "/posts/10/media"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(len(self.db.downloads), 1)

    def test_private_owner_still_has_access(self):
        self.db.viewer = 1
        self.db.rows["posts"][0]["visibility"] = "private"
        r = self.client.get("/posts/10")
        self.assert_not_cached(r)
        self.assertTrue(r.json()["isMine"])
        self.assert_anonymous(r.json())
        self.assert_not_cached(self.client.get("/posts/10/media"))

    def test_profile_projection_and_block(self):
        r = self.client.get("/posts/people/1")
        self.assert_not_cached(r)
        self.assertEqual(set(r.json()), {"userId", "nickname", "profileImageUrl"})
        for blocker, blocked in ((1, 2), (2, 1)):
            self.db.rows["user_blocks"] = [{"id": 1, "blocker_id": blocker, "blocked_id": blocked}]
            self.assertEqual(self.client.get("/posts/people/1").status_code, 404)

    def test_unauthenticated_reads_denied(self):
        self.db.viewer = None
        for path in ("/posts", "/posts/10", "/posts/10/comments", "/posts/10/media", "/posts/people/1"):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.db.reads, [])
        self.assertEqual(self.db.downloads, [])
        self.assertEqual(self.db.rpc_calls, [])
