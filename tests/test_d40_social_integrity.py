# tests/test_d40_social_integrity.py
"""API regression tests; use only fake Supabase objects, never production data."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

from fastapi import HTTPException
from routers import chat, comments, friends, notes, posts


class RPCDB:
    def __init__(self, response=None, error=None):
        self.response, self.error = response, error
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        return self

    def execute(self):
        if self.error:
            raise self.error
        return SimpleNamespace(data=self.response)

    def table(self, name):
        raise AssertionError("Unexpected direct DB access: " + name)


class SocialIntegrityTests(TestCase):
    user = {"user_id": 42}
    client_id = UUID("00000000-0000-4000-8000-000000000001")

    def error(self, status, func, *args, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            func(*args, **kwargs)
        self.assertEqual(caught.exception.status_code, status)

    def test_invalid_post_inputs_do_not_write(self):
        for field, value in (
            ("category", []), ("category", {}), ("title", 12),
            ("content", {}), ("content", None), ("isAnonymous", "false"),
            ("isAnonymous", 1), ("visibility", []),
        ):
            with self.subTest(field=field, value=value):
                db = RPCDB()
                body = {"category": "share", "content": "hello", field: value}
                self.error(400, posts.create_post, body, self.user, db)
                self.assertEqual(db.calls, [])

    def test_invalid_comment_inputs_do_not_write(self):
        for field, value in (
            ("content", 12), ("content", None), ("content", {}),
            ("isAnonymous", "false"), ("isEncouragement", "true"),
            ("isAnonymous", 1), ("isEncouragement", 1),
        ):
            db = RPCDB()
            with self.subTest(field=field, value=value), patch.object(
                comments, "require_post_access", return_value={"id": 10}
            ):
                self.error(400, comments.create_comment, 10,
                           {"content": "hello", field: value}, self.user, db)
                self.assertEqual(db.calls, [])

    def test_anonymous_encouragement_rejected(self):
        db = RPCDB()
        with patch.object(comments, "require_post_access", return_value={}):
            self.error(400, comments.create_comment, 10, {
                "content": "hello", "isAnonymous": True, "isEncouragement": True,
            }, self.user, db)

    def test_post_creation_uses_one_atomic_rpc(self):
        row = {"id": 10, "user_id": 42, "category": "share",
               "title": "title", "content": "hello", "visibility": "friends",
               "is_anon": True}
        db = RPCDB({"post": row})
        with patch.object(posts, "_attach_author_names"):
            output = posts.create_post({
                "user_id": 999, "category": "share", "title": " title ",
                "content": " hello ", "isAnonymous": True, "visibility": "friends",
            }, self.user, db)
        self.assertEqual(db.calls, [("d40_create_community_post_v1", {
            "p_actor": 42, "p_category": "share", "p_title": "title",
            "p_content": "hello", "p_is_anon": True, "p_visibility": "friends",
        })])
        self.assertEqual(output["id"], 10)
        self.assertIsNone(output["authorUserId"])

    def test_failed_create_does_not_retry_or_report_success(self):
        db = RPCDB(error=RuntimeError("private connection error"))
        self.error(503, posts.create_post,
                   {"category": "share", "content": "hello"}, self.user, db)
        self.assertEqual(len(db.calls), 1)

    def test_like_unlike_use_atomic_rpc(self):
        with patch.object(posts, "require_post_access", return_value={}):
            for action, fn, liked in (
                ("like", posts.like_post, True), ("unlike", posts.unlike_post, False)
            ):
                db = RPCDB({"post_id": "10", "liked": liked, "likes_count": 3})
                self.assertEqual(fn(10, self.user, db), {"liked": liked, "likesCount": 3})
                self.assertEqual(db.calls, [("d40_community_interaction_v1", {
                    "p_actor": 42, "p_post_id": 10, "p_action": action,
                    "p_viewed_on": None,
                })])

    def test_denied_like_does_not_call_rpc(self):
        db = RPCDB()
        with patch.object(posts, "require_post_access",
                          side_effect=HTTPException(404, "Post not found")):
            self.error(404, posts.like_post, 10, self.user, db)
        self.assertEqual(db.calls, [])

    def test_malformed_like_response_fails_closed(self):
        with patch.object(posts, "require_post_access", return_value={}):
            for response in ({}, {"post_id": "11", "liked": True, "likes_count": 3},
                             {"post_id": "10", "liked": True, "likes_count": True},
                             {"post_id": "10", "liked": False, "likes_count": 3}):
                self.error(503, posts.like_post, 10, self.user, RPCDB(response))

    def test_friend_actions_use_authenticated_identity(self):
        cases = [("request", friends.send_friend_request, "pending"),
                 ("accept", friends.accept_friend_request, "accepted"),
                 ("reject", friends.reject_friend_request, "removed"),
                 ("cancel", friends.cancel_friend_request, "removed"),
                 ("remove", friends.remove_friend, "removed")]
        for action, fn, state in cases:
            result = {"status": state}
            if state != "removed":
                result["friendship_id"] = "11"
            db = RPCDB(result)
            with self.subTest(action=action), patch.object(friends, "get_supabase", return_value=db):
                self.assertEqual(fn(99, self.user), result)
                self.assertEqual(db.calls, [("weavemo_friend_action", {
                    "p_actor": 42, "p_target": 99, "p_action": action})])

    def test_friend_error_and_wrong_success(self):
        for result, code in [({"error": "unavailable"}, 404),
                             ({"error": "incoming_request_exists"}, 409),
                             ({}, 503), ({"status": "accepted"}, 503),
                             ({"error": {"bad": "data"}}, 503)]:
            with patch.object(friends, "get_supabase", return_value=RPCDB(result)):
                self.error(code, friends.send_friend_request, 99, self.user)

    def test_block_response_matches_action(self):
        for fn, expected in ((friends.block_user, True), (friends.unblock_user, False)):
            with patch.object(friends, "get_supabase", return_value=RPCDB({"blocked": expected})):
                self.assertEqual(fn(99, self.user), {"blocked": expected})
            with patch.object(friends, "get_supabase", return_value=RPCDB({"blocked": not expected})):
                self.error(503, fn, 99, self.user)

    def test_note_sender_identity_and_idempotency_key(self):
        body = notes.SendNoteRequest(body="hello", client_message_id=self.client_id)
        result = {"id": "1", "sender_id": "42", "recipient_id": "99",
                  "body": "hello", "client_message_id": str(self.client_id),
                  "reply_to_id": None, "created_at": "2026-12-18T07:00:00Z"}
        db = RPCDB(result)
        with patch.object(notes, "get_supabase", return_value=db):
            self.assertEqual(notes.send_note(body, 99, self.user), result)
            self.assertEqual(db.calls[0], ("weavemo_send_friend_note", {
                "p_actor": 42, "p_target": 99, "p_body": "hello",
                "p_client_message_id": str(self.client_id), "p_reply_to_id": None,
            }))
            result["sender_id"] = "999"
            self.error(503, notes.send_note, body, 99, self.user)

    def test_chat_sender_identity_and_idempotency_key(self):
        body = chat.SendMessageRequest(body="hello", client_message_id=self.client_id)
        result = {"id": "1", "conversation_id": "10", "sender_id": "42",
                  "body": "hello", "client_message_id": str(self.client_id),
                  "created_at": "2026-12-18T07:00:00Z"}
        db = RPCDB(result)
        with patch.object(chat, "get_supabase", return_value=db):
            self.assertEqual(chat.send_chat_message(body, 10, self.user), result)
            self.assertEqual(db.calls[0], ("weavemo_send_chat_message", {
                "p_actor": 42, "p_conversation_id": 10, "p_body": "hello",
                "p_client_message_id": str(self.client_id),
            }))
            result["sender_id"] = "999"
            self.error(503, chat.send_chat_message, body, 10, self.user)

    def test_messaging_malformed_errors_and_transport(self):
        for module, call in ((chat, chat.call_chat_rpc), (notes, notes.call_notes_rpc)):
            for db in (RPCDB({"error": ["bad"]}), RPCDB(error=RuntimeError("private"))):
                with patch.object(module, "get_supabase", return_value=db):
                    self.error(503, call, "fixture", {})
        self.assertFalse(chat.is_valid_id("9" * 5000))

    def test_note_and_chat_known_permission_errors(self):
        for module, call in ((chat, chat.call_chat_rpc), (notes, notes.call_notes_rpc)):
            with patch.object(module, "get_supabase",
                              return_value=RPCDB({"error": "messaging_restricted"})):
                self.error(403, call, "fixture", {})
