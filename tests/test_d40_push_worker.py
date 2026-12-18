# tests/test_d40_push_worker.py
"""Offline regression tests: no Supabase credentials, database writes or network."""
import importlib.util
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SUB = dict(id=11, user_id=4, endpoint="https://fcm.googleapis.com/fcm/send/test",
           p256dh="test-public-key", auth="test-auth")
USER = dict(id=4, locale="en-US", notification_timezone="America/Phoenix",
            notif_time_am="08:00", notif_time_pm=None, is_active=True)
DUE = dict(notification_kind="morning", local_date="2026-12-18")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Duplicate(Exception):
    code = "23505"


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.op, self.filters, self.data = "select", [], None
    def select(self, *a): return self
    def order(self, *a, **kw): return self
    def limit(self, *a): return self
    def eq(self, k, v): self.filters.append((k, v)); return self
    def gt(self, *a): return self
    def lte(self, *a): return self
    def insert(self, data): self.op, self.data = "insert", data; return self
    def update(self, data): self.op, self.data = "update", data; return self
    def delete(self): self.op = "delete"; return self
    def execute(self):
        self.db.calls.append((self.table, self.op, self.filters, self.data))
        key = (self.table, self.op)
        if key not in self.db.responses or not self.db.responses[key]:
            raise AssertionError(f"Unexpected operation {key}")
        value = self.db.responses[key].pop(0)
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(data=value)


class FakeDB:
    def __init__(self, responses):
        self.responses = {k:list(v) for k,v in responses.items()}
        self.calls = []
    def table(self, name): return Query(self, name)
    def rpc(self, name, params): return Query(self, name)
    def assert_consumed(self, test):
        test.assertFalse(any(self.responses.values()), self.responses)


class PushWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import private module instances with isolated stub dependencies.
        # Never replace the application's modules outside this context.
        fake = {}
        for key in ("config", "config.settings", "db", "db.database",
                    "services", "pywebpush"):
            fake[key] = ModuleType(key)
        fake["config.settings"].settings = SimpleNamespace(
            VAPID_PRIVATE_KEY="test-key", VAPID_SUBJECT="mailto:test@example.invalid")
        fake["db.database"].get_supabase = Mock(side_effect=AssertionError("Real DB forbidden"))
        fake["pywebpush"].webpush = Mock(side_effect=AssertionError("Real push forbidden"))
        class WebPushException(Exception):
            def __init__(self, response):
                self.response = response
        fake["pywebpush"].WebPushException = WebPushException
        with patch.dict(sys.modules, fake):
            cls.schedule = load("d40_test_schedule", ROOT/"services/notification_schedule.py")
            cls.sender = load("d40_test_sender", ROOT/"services/push_sender.py")
            with patch.dict(sys.modules, {"services.notification_schedule": cls.schedule,
                                         "services.push_sender": cls.sender}):
                cls.workers = {kind:load("d40_test_"+kind, ROOT/f"{kind}_push_worker.py")
                               for kind in ("chat","note","moderation")}
                cls.reminder = load("d40_test_reminder", ROOT/"notification_worker.py")
                with patch.dict(sys.modules, {"notification_worker": cls.reminder}):
                    cls.all_worker = load("d40_test_all", ROOT/"notification_worker_all.py")

    def setUp(self):
        cm = redirect_stdout(StringIO())
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)

    def test_timezone_window_and_midnight(self):
        get = self.schedule.get_due_notifications
        self.assertEqual(len(get(USER, datetime(2026,12,18,15,0,tzinfo=timezone.utc))),1)
        self.assertEqual(get(USER, datetime(2026,12,18,15,2,tzinfo=timezone.utc)),[])
        user = dict(USER, notif_time_am="23:59")
        due = get(user, datetime(2026,12,19,7,0,tzinfo=timezone.utc))
        self.assertEqual(due[0]["local_date"],"2026-12-18")
        self.assertEqual(get(dict(USER, notification_timezone="Invalid/Zone")),[])

    def test_dst_fold_and_gap(self):
        get = self.schedule.get_due_notifications
        user = dict(USER, notification_timezone="America/New_York",notif_time_am="01:30")
        self.assertEqual(len(get(user,datetime(2026,11,1,5,30,tzinfo=timezone.utc))),1)
        self.assertEqual(get(user,datetime(2026,11,1,6,30,tzinfo=timezone.utc)),[])
        user["notif_time_am"] = "02:30"
        self.assertEqual(get(user,datetime(2026,3,8,7,30,tzinfo=timezone.utc)),[])

    def test_sender_statuses_and_allowlist(self):
        with patch.object(self.sender,"get_encoded_private_key",return_value="fake"),              patch.object(self.sender,"webpush") as send:
            for status, expected in [(201,"accepted"),(410,"expired"),(404,"expired"),(429,"failed"),(500,"failed")]:
                with self.subTest(status=status):
                    send.return_value = SimpleNamespace(status_code=status)
                    self.assertEqual(self.sender.send_push(SUB,{}),(expected,status))
            for status, expected in [(410,"expired"),(429,"failed")]:
                send.side_effect = self.sender.WebPushException(SimpleNamespace(status_code=status))
                self.assertEqual(self.sender.send_push(SUB,{}),(expected,status))
            send.reset_mock()
            self.assertEqual(self.sender.send_push(dict(SUB,endpoint="https://example.invalid/"),{}),("failed",None))
            send.assert_not_called()

    def claim_data(self, kind):
        return dict(send=True, subscription=SUB, recipient_id=4, kind={
            "chat":"message","note":"note","moderation":"admin_report"}[kind],
            locale="en-US", sender_name="test", sender_id=9, conversation_id=2,
            note_id=3, report_id=5, notification_id=6)

    def test_all_queue_workers_count_failed_send(self):
        for kind, worker in self.workers.items():
            with self.subTest(kind=kind):
                table=f"{kind}_push_deliveries"
                db=FakeDB({(table,"select"):[ [{"id":12}] ],
                           (f"weavemo_claim_{kind}_push","select"):[self.claim_data(kind)],
                           (table,"update"):[[]]})
                with patch.object(worker,"get_supabase",return_value=db),                      patch.object(worker,"send_push",return_value=("failed",503)) as send:
                    self.assertEqual(worker.run_cycle(False),1)
                    send.assert_called_once()
                self.assertIn(("status","claimed"),db.calls[-1][2])
                db.assert_consumed(self)

    def test_queue_claim_false_and_dry_run(self):
        for kind, worker in self.workers.items():
            with self.subTest(kind=kind):
                table=f"{kind}_push_deliveries"
                for dry in (True,False):
                    responses={(table,"select"):[ [{"id":12}] ]}
                    if not dry:
                        responses[(f"weavemo_claim_{kind}_push","select")]=[{"send":False}]
                    db=FakeDB(responses)
                    with patch.object(worker,"get_supabase",return_value=db),                          patch.object(worker,"send_push") as send:
                        self.assertEqual(worker.run_cycle(dry),0)
                        send.assert_not_called()
                    db.assert_consumed(self)

    def test_expired_cleanup_uses_claimed_key_snapshot(self):
        for kind, worker in self.workers.items():
            with self.subTest(kind=kind):
                table=f"{kind}_push_deliveries"
                db=FakeDB({(table,"select"):[ [{"id":12}] ],
                           (f"weavemo_claim_{kind}_push","select"):[self.claim_data(kind)],
                           (table,"update"):[[]],("push_subscriptions","delete"):[[]]})
                with patch.object(worker,"get_supabase",return_value=db),                      patch.object(worker,"send_push",return_value=("expired",410)):
                    self.assertEqual(worker.run_cycle(False),0)
                self.assertEqual(dict(db.calls[-1][2]),SUB)
                db.assert_consumed(self)

    def reminder_db(self, claim, update=None, delete=None, user=None):
        responses={("push_subscriptions","select"):[[SUB]],("users","select"):[[USER] if user is None else user]}
        if user != []:
            responses[("notification_deliveries","insert")]=[claim]
        if update is not None:
            responses[("notification_deliveries","update")]=[update]
        if delete is not None:
            responses[("push_subscriptions","delete")]=[delete]
        return FakeDB(responses)

    def run_reminder(self, db, expected, send_result=("accepted",201), sends=1):
        with patch.object(self.reminder,"get_supabase",return_value=db),              patch.object(self.reminder,"get_due_notifications",return_value=[DUE]),              patch.object(self.reminder,"save_inbox_notification",return_value=True),              patch.object(self.reminder,"send_push",return_value=send_result) as send:
            self.assertEqual(self.reminder.process_subscription(11,expected_user_id=4),expected)
            self.assertEqual(send.call_count,sends)
        db.assert_consumed(self)
        self.assertIn(("user_id",4),db.calls[0][2])
        self.assertIn(("is_active",True),db.calls[1][2])

    def test_reminder_duplicate_does_not_send(self):
        self.run_reminder(self.reminder_db(Duplicate()),0,sends=0)

    def test_reminder_claim_failure_does_not_send(self):
        self.run_reminder(self.reminder_db(RuntimeError()),1,sends=0)

    def test_reminder_inactive_user_does_not_send(self):
        self.run_reminder(self.reminder_db(None,user=[]),0,sends=0)

    def test_reminder_failed_send_reported(self):
        db=self.reminder_db([{"id":12}],update=[])
        self.run_reminder(db,1,("failed",503))
        self.assertIn(("status","claimed"),db.calls[-1][2])

    def test_reminder_ambiguous_save_is_not_retried(self):
        self.run_reminder(self.reminder_db([{"id":12}],update=RuntimeError()),1)

    def test_reminder_expired_snapshot(self):
        db=self.reminder_db([{"id":12}],update=[],delete=[])
        self.run_reminder(db,0,("expired",410))
        self.assertEqual(dict(db.calls[-1][2]),SUB)

    def test_all_worker_error_and_active_filter(self):
        db=FakeDB({("users","select"):[[{"id":4}],[USER]]})
        with patch.object(self.all_worker,"get_supabase",return_value=db),              patch.object(self.all_worker,"process_user",return_value=1) as process:
            self.assertEqual(self.all_worker.run_cycle(False,True),1)
            process.assert_called_once()
        for call in db.calls:
            self.assertIn(("is_active",True),call[2])
        db.assert_consumed(self)

    def test_all_worker_device_error_count(self):
        db=FakeDB({("push_subscriptions","select"):[[{"id":11}],[{"id":11}]]})
        with patch.object(self.all_worker,"get_due_notifications",return_value=[DUE]),              patch.object(self.all_worker,"save_inbox_notification",return_value=True),              patch.object(self.all_worker,"process_subscription",return_value=1) as process:
            self.assertEqual(self.all_worker.process_user(db,USER,True),1)
            process.assert_called_once_with(11,expected_user_id=4)
        db.assert_consumed(self)

    def test_once_exit_codes(self):
        for module, args, target in [
            (self.reminder,["worker","--subscription-id","11","--once"],"process_subscription"),
            (self.all_worker,["worker","--once"],"run_cycle"),
        ]:
            for count in (0,1):
                with self.subTest(module=module.__name__,count=count),                      patch.object(sys,"argv",args),                      patch.object(module,"get_encoded_private_key",return_value="fake"),                      patch.object(module,target,return_value=count):
                    with self.assertRaises(SystemExit) as exc:
                        module.main()
                    self.assertEqual(exc.exception.code,count)


if __name__=="__main__":
    unittest.main()
