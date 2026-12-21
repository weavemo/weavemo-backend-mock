# tests/test_d46_deep_reflections.py
import re
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from pydantic import ValidationError
from schemas.mood import MoodInput, DeepReflectionInput
from services.deep_reflection import QUESTION_KEYS_BY_SLOT, reflection_window, validate_deep_reflections


def item(slot=1, key="deep_v2_1_work_1", answer="  A moment  "):
    return DeepReflectionInput(slot=slot, questionKey=key, answer=answer)


class ReflectionRules(unittest.TestCase):
    def test_optional_and_legacy(self):
        self.assertIsNone(MoodInput(mainValence=0, energy=3).reflectionAnswers)
        self.assertEqual(validate_deep_reflections([]), [])
        self.assertEqual(MoodInput(mainValence=0, energy=3, reflectionQuestionKey="reflection_morning_1", reflectionAnswer="hi").reflectionAnswer, "hi")

    def test_two_answers_trimmed(self):
        rows = validate_deep_reflections([item(), item(2, "deep_v2_2_worry_1", "  걱정  ")])
        self.assertEqual(rows, [{"slot": 1, "question_key": "deep_v2_1_work_1", "answer": "A moment"}, {"slot": 2, "question_key": "deep_v2_2_worry_1", "answer": "걱정"}])

    def test_second_without_first(self):
        self.assertEqual(validate_deep_reflections([item(2, "deep_v2_2_rest_1")])[0]["slot"], 2)

    def test_duplicate_slot(self):
        with self.assertRaises(ValueError):
            validate_deep_reflections([item(), item(key="deep_v2_1_family_1")])

    def test_wrong_slot_and_unknown_key(self):
        for bad in [item(2), item(key="reflection_morning_1"), item(key="deep_v2_1_work_3")]:
            with self.subTest(bad=bad.questionKey), self.assertRaises(ValueError):
                validate_deep_reflections([bad])

    def test_blank(self):
        with self.assertRaises(ValueError):
            validate_deep_reflections([item(answer=" \t \r\n")])

    def test_schema_strict(self):
        for overrides in [{"slot": True}, {"slot": 3}, {"answer": "x"*201}, {"user_id": 123}]:
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                DeepReflectionInput(**({"slot": 1, "questionKey": "deep_v2_1_work_1", "answer": "ok"} | overrides))

    def test_limit(self):
        with self.assertRaises(ValidationError):
            MoodInput(mainValence=0, energy=3, reflectionAnswers=[item(), item(), item()])

    def test_today_local_date(self):
        now = datetime(2026, 12, 20, 3, tzinfo=timezone.utc)
        self.assertEqual(reflection_window("today", None, -420, now), ("2026-12-19T07:00:00", "2026-12-20T07:00:00"))
        self.assertEqual(reflection_window("today", None, 540, now), ("2026-12-19T15:00:00", "2026-12-20T15:00:00"))

    def test_week_boundary(self):
        self.assertEqual(reflection_window("week", date(2026,12,14), -420), ("2026-12-14T07:00:00", "2026-12-21T07:00:00"))
        with self.assertRaises(ValueError):
            reflection_window("week", date(2026,12,15), 0)
        with self.assertRaises(ValueError):
            reflection_window("today", date(2026,12,14), 0)

    def test_sql_key_bank_and_guards(self):
        sql = (Path(__file__).resolve().parents[1] / "sql/D46-06-deep-reflections.sql").read_text(encoding="utf8")
        self.assertEqual(set(re.findall(r"'(deep_v2_[12]_[a-z_]+_[12])'", sql)), set().union(*QUESTION_KEYS_BY_SLOT.values()))
        self.assertEqual(sql.count("v_mood_id := public.save_mood_entry_with_reflection("), 1)
        self.assertIn("ENABLE ROW LEVEL SECURITY", sql)
        self.assertIn("PRIMARY KEY (mood_id, slot)", sql)
        self.assertIn("m.user_id = p_user_id", sql)
        self.assertIn("JOIN public.mood_reflection_answers", sql)
        self.assertIn("JOIN public.d46_mood_deep_reflections", sql)
        self.assertIn("FROM PUBLIC, anon, authenticated, service_role", sql)


class MockDB:
    def __init__(self, data):
        self.data = data
        self.calls = []
    def rpc(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.data))


class RouterTests(unittest.TestCase):
    def test_save_is_single_rpc_and_owner_bound(self):
        from routers.mood import submit_mood
        db = MockDB(13)
        result = submit_mood(MoodInput(mainValence=-1, energy=2, reflectionAnswers=[item(), item(2, "deep_v2_2_rest_1")]), db, {"user_id": 7})
        self.assertEqual(result.moodId, 13)
        self.assertEqual(len(db.calls), 1)
        name, args = db.calls[0]
        self.assertEqual(name, "d46_save_mood_with_reflections_v1")
        self.assertEqual(args["p_user_id"], 7)
        self.assertEqual(len(args["p_reflections"]), 2)

    def test_legacy_and_no_answers_use_old_rpc(self):
        from routers.mood import submit_mood
        for payload in [MoodInput(mainValence=0, energy=3), MoodInput(mainValence=0, energy=3, reflectionAnswers=[]), MoodInput(mainValence=0, energy=3, reflectionQuestionKey="reflection_morning_1", reflectionAnswer="hello")]:
            db = MockDB(1)
            submit_mood(payload, db, {"user_id": 7})
            self.assertEqual(db.calls[0][0], "save_mood_entry_with_reflection")

    def test_mixed_payload_rejected_without_write(self):
        from fastapi import HTTPException
        from routers.mood import submit_mood
        db = MockDB(1)
        with self.assertRaises(HTTPException) as error:
            submit_mood(MoodInput(mainValence=0, energy=3, reflectionAnswers=[item()], reflectionAnswer="legacy"), db, {"user_id": 7})
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(db.calls, [])

    def test_read_owner_and_no_cache(self):
        from routers.mood import get_reflection_insights
        db = MockDB({"items": [], "totalCount": 0})
        response = get_reflection_insights("week", date(2026,12,14), -420, db, {"user_id": 7})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(db.calls, [("d46_read_mood_reflections_v1", {
            "p_user_id": 7, "p_start_utc": "2026-12-14T07:00:00", "p_end_utc": "2026-12-21T07:00:00"
        })])

    def test_read_bad_response_rejected(self):
        from fastapi import HTTPException
        from routers.mood import get_reflection_insights
        with self.assertRaises(HTTPException) as error:
            get_reflection_insights("today", None, 0, MockDB(None), {"user_id": 7})
        self.assertEqual(error.exception.status_code, 503)
