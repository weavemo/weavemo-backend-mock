# tests/test_w09_registration_timezone.py

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from routers import auth
from schemas.auth import RegisterRequest


class TestRegistrationTimezone(TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.database = MagicMock()
        self.table = self.database.table.return_value
        self.table.select.return_value.eq.return_value.limit.return_value.execute.return_value = (
            SimpleNamespace(data=[])
        )
        self.user = SimpleNamespace(
            id="11111111-1111-4111-8111-111111111111",
            email="test@example.com",
            identities=[object()],
        )
        self.session = SimpleNamespace(
            access_token="access", refresh_token="refresh", expires_in=3600
        )
        self.client.auth.sign_up.return_value = SimpleNamespace(
            user=self.user, session=self.session
        )
        self.table.insert.side_effect = lambda fields: self.result(
            {"id": 1, **fields}
        )
        self.table.update.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[{"id": 1, "timezone": "America/Phoenix"}])
        )
        for name, value in (
            ("get_supabase", self.client),
            ("get_database_supabase", self.database),
        ):
            patcher = patch.object(auth, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def result(row):
        query = MagicMock()
        query.execute.return_value = SimpleNamespace(data=[row])
        return query

    def request(self, timezone):
        return RegisterRequest(
            email="test@example.com",
            password="example-pass",
            nickname="Test",
            locale="en-US",
            notificationTimezone=timezone,
        )

    def test_new_profile_stores_account_and_notification_timezone(self):
        result = auth.register(self.request("Asia/Seoul"))
        payload = self.table.insert.call_args.args[0]
        self.assertEqual(payload["timezone"], "Asia/Seoul")
        self.assertEqual(payload["notification_timezone"], "Asia/Seoul")
        self.assertFalse(result["confirmationRequired"])
        self.assertEqual(result["user"]["notificationTimezone"], "Asia/Seoul")
        self.table.update.assert_not_called()

    def test_dst_zone_preserved_as_iana_name(self):
        auth.register(self.request("America/New_York"))
        self.assertEqual(
            self.table.insert.call_args.args[0]["timezone"], "America/New_York"
        )

    def test_existing_profile_never_changes_reward_calendar(self):
        self.table.select.return_value.eq.return_value.limit.return_value.execute.return_value = (
            SimpleNamespace(data=[{"id": 1}])
        )
        auth.register(self.request("Asia/Seoul"))
        payload = self.table.update.call_args.args[0]
        self.assertNotIn("timezone", payload)
        self.assertEqual(payload["notification_timezone"], "Asia/Seoul")
        self.table.insert.assert_not_called()

    def test_duplicate_signup_obfuscated_response_does_not_write_profile(self):
        self.user.identities = []
        self.client.auth.sign_up.return_value.session = None
        self.assertEqual(
            auth.register(self.request("Asia/Seoul")),
            {"confirmationRequired": True},
        )
        self.database.table.assert_not_called()

    def test_invalid_timezone_rejected_before_signup(self):
        with self.assertRaises(HTTPException) as error:
            auth.register(self.request("Not/A_Real_Zone"))
        self.assertEqual(error.exception.status_code, 400)
        self.client.auth.sign_up.assert_not_called()
        self.database.table.assert_not_called()

    def test_email_confirmation_still_initializes_account_timezone(self):
        self.client.auth.sign_up.return_value.session = None
        result = auth.register(self.request("Europe/London"))
        self.assertEqual(result, {"confirmationRequired": True})
        self.assertEqual(self.table.insert.call_args.args[0]["timezone"], "Europe/London")

    def test_profile_write_failure_does_not_delete_auth_account(self):
        self.table.insert.side_effect = RuntimeError("write failed")
        with self.assertRaises(HTTPException) as error:
            auth.register(self.request("Asia/Seoul"))
        self.assertEqual(error.exception.status_code, 503)
        self.client.auth.admin.delete_user.assert_not_called()
