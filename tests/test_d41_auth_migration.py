# tests/test_d41_auth_migration.py

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

import httpx
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError

from config.settings import Settings, settings
from core import supabase as public_client
from db import database
from dependencies import auth
from services import analysis_feedback as feedback

UID = "11111111-1111-4111-8111-111111111111"
EMAIL = "fixture@example.invalid"
TOKEN = "synthetic.header.signature"
SECRET = "a" * 64
OTHER_SECRET = "b" * 64


class TestAuthMigration(TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = (
            SimpleNamespace(data=[{"id": 42, "plan": "free", "nickname": "fixture"}])
        )
        self.credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=TOKEN)
        verify_patch = patch.object(auth._auth_transport, "get")
        self.verify = verify_patch.start()
        self.addCleanup(verify_patch.stop)
        self.verify.return_value = httpx.Response(
            200, json={"id": UID, "email": EMAIL, "role": "authenticated"}
        )

    def test_verified_identity_and_public_header(self):
        result = auth.get_current_user(self.credentials, self.db)
        self.assertEqual(result["auth_uid"], UID)
        self.assertEqual(result["email"], EMAIL)
        self.assertEqual(result["user_id"], 42)
        self.verify.assert_called_once_with(
            f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/user",
            headers={"apikey": settings.SUPABASE_PUBLISHABLE_KEY,
                     "Authorization": f"Bearer {TOKEN}"},
        )
        self.db.table.return_value.select.return_value.eq.assert_called_once_with("auth_uid", UID)

    def test_invalid_token_no_db_access(self):
        for status in (400, 401, 403):
            with self.subTest(status=status):
                self.verify.return_value = httpx.Response(status)
                with self.assertRaises(HTTPException) as err:
                    auth.get_current_user(self.credentials, self.db)
                self.assertEqual(err.exception.status_code, 401)
        self.db.table.assert_not_called()

    def test_api_key_is_not_user_token(self):
        with self.assertRaises(HTTPException) as err:
            auth.verify_access_user("sb_secret_fixture_not_a_token")
        self.assertEqual(err.exception.status_code, 401)
        self.verify.assert_not_called()

    def test_transport_and_service_failure_are_503(self):
        for status in (429, 500, 503, 302):
            with self.subTest(status=status):
                self.verify.return_value = httpx.Response(status)
                with self.assertRaises(HTTPException) as err:
                    auth.get_current_user(self.credentials, self.db)
                self.assertEqual(err.exception.status_code, 503)
        self.verify.side_effect = httpx.ReadTimeout("fixture")
        with self.assertRaises(HTTPException) as err:
            auth.get_current_user(self.credentials, self.db)
        self.assertEqual(err.exception.status_code, 503)
        self.db.table.assert_not_called()

    def test_malformed_user_response_fails_closed(self):
        for data in ([], {}, {"id": "not-uuid"}, {"id": None}):
            with self.subTest(data=data):
                self.verify.return_value = httpx.Response(200, json=data)
                with self.assertRaises(HTTPException) as err:
                    auth.get_current_user(self.credentials, self.db)
                self.assertEqual(err.exception.status_code, 503)
        self.db.table.assert_not_called()

    def test_non_authenticated_or_email_missing_fails_closed(self):
        for role, email in (("service_role", EMAIL), ("anon", EMAIL), ("authenticated", None)):
            with self.subTest(role=role, email=email):
                self.verify.return_value = httpx.Response(
                    200, json={"id": UID, "email": email, "role": role}
                )
                with self.assertRaises(HTTPException) as err:
                    auth.get_current_user(self.credentials, self.db)
                self.assertEqual(err.exception.status_code, 401)
        self.db.table.assert_not_called()

    def test_new_user_created_only_after_verification(self):
        table = self.db.table.return_value
        table.select.return_value.eq.return_value.limit.return_value.execute.return_value = (
            SimpleNamespace(data=[])
        )
        table.insert.return_value.execute.return_value = SimpleNamespace(data=[{"id": 43}])
        result = auth.get_current_user(self.credentials, self.db)
        self.assertEqual(result["user_id"], 43)
        table.insert.assert_called_once_with(
            {"auth_uid": UID, "email": EMAIL, "nickname": "fixture"}
        )

    def test_public_auth_creates_separate_nonpersistent_clients(self):
        with patch.object(public_client, "create_client", side_effect=[object(), object()]) as create:
            self.assertIsNot(public_client.get_supabase(), public_client.get_supabase())
            self.assertEqual(create.call_count, 2)
            for call in create.call_args_list:
                self.assertEqual(call.args[1], settings.SUPABASE_PUBLISHABLE_KEY)
                self.assertFalse(call.kwargs["options"].persist_session)
                self.assertFalse(call.kwargs["options"].auto_refresh_token)

    def test_database_client_uses_only_new_secret_key(self):
        with patch.object(database, "_supabase", None), patch.object(database, "create_client") as create, patch.object(database.httpx, "Client"):
            database.get_supabase()
            database.get_supabase()
            create.assert_called_once()
            self.assertEqual(create.call_args.args[1], settings.SUPABASE_SECRET_KEY)
            self.assertFalse(create.call_args.kwargs["options"].persist_session)

    def test_settings_reject_legacy_or_mixed_keys(self):
        kwargs = {"_env_file": None,
                  "SUPABASE_URL": "https://fixture.supabase.co",
                  "SUPABASE_SECRET_KEY": "sb_secret_fixture",
                  "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_fixture",
                  "ANALYSIS_FEEDBACK_SECRET": SECRET}
        self.assertEqual(Settings(**kwargs).ANALYSIS_FEEDBACK_SECRET, SECRET)
        for override in (
            {"SUPABASE_SECRET_KEY": "old.jwt.secret"},
            {"SUPABASE_PUBLISHABLE_KEY": "old.jwt.anon"},
            {"ANALYSIS_FEEDBACK_SECRET": "short"},
            {"ANALYSIS_FEEDBACK_SECRET": "sb_secret_" + SECRET},
        ):
            with self.subTest(field=next(iter(override))):
                with self.assertRaises(ValidationError):
                    Settings(**{**kwargs, **override})

    def test_feedback_tokens_bound_to_independent_secret_and_user(self):
        with patch.object(feedback.settings, "ANALYSIS_FEEDBACK_SECRET", SECRET):
            context = feedback.build_feedback_context(42, "today", 0, {"points": [1]})
            claims = feedback.verify_feedback_token(context["token"], 42)
            self.assertEqual(claims["report_key"], context["reportKey"])
            with self.assertRaises(HTTPException):
                feedback.verify_feedback_token(context["token"], 43)
        with patch.object(feedback.settings, "ANALYSIS_FEEDBACK_SECRET", OTHER_SECRET):
            with self.assertRaises(HTTPException):
                feedback.verify_feedback_token(context["token"], 42)
            other = feedback.build_feedback_context(42, "today", 0, {"points": [1]})
            self.assertNotEqual(other["reportKey"], context["reportKey"])

    def test_real_pinned_sdk_builds_new_key_clients_without_requests(self):
        from supabase import create_client, ClientOptions

        for key in ("sb_publishable_fixture", "sb_secret_fixture"):
            with self.subTest(key_type=key.split("_")[1]):
                client = create_client(
                    "https://fixture.supabase.co", key,
                    options=ClientOptions(auto_refresh_token=False, persist_session=False),
                )
                self.assertEqual(client.supabase_key, key)

    def test_profile_sync_uses_confirmed_server_email(self):
        from routers import user

        db = MagicMock()
        db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.side_effect = [
            SimpleNamespace(data=[{"level": 3, "xp": 206}]),
            SimpleNamespace(data=[{"email": "old@example.invalid"}]),
        ]
        identity = {"auth_uid": UID, "user_id": 42, "email": EMAIL}
        with patch.object(user, "get_supabase", return_value=db):
            result = user.get_my_profile(identity)
        self.assertEqual(result["user"]["email"], EMAIL)
        db.table.return_value.update.assert_called_once_with({"email": EMAIL})
        db.table.return_value.update.return_value.eq.assert_called_once_with("id", 42)

    def test_password_check_and_account_update_use_public_key(self):
        from routers import user

        with patch.object(user.httpx, "post", return_value=httpx.Response(200, json={"user": {"id": UID}})) as post:
            user.verify_current_password(EMAIL, "fixture", UID)
            self.assertEqual(post.call_args.kwargs["headers"], {"apikey": settings.SUPABASE_PUBLISHABLE_KEY})
        with patch.object(user.httpx, "put", return_value=httpx.Response(200, json={})) as put:
            user.update_auth_user(TOKEN, {"email": EMAIL})
            self.assertEqual(put.call_args.kwargs["headers"], {
                "apikey": settings.SUPABASE_PUBLISHABLE_KEY,
                "Authorization": f"Bearer {TOKEN}",
            })
