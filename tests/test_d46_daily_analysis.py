# tests/test_d46_daily_analysis.py
from services.mood_detail_service import build_mood_details

MOODS = [
    {"id": 1, "date": "2026-12-20", "recorded_at": "2026-12-20T13:23:00Z", "main_valence": 1, "energy": 4, "trigger_type": "work"},
    {"id": 2, "date": "2026-12-20", "recorded_at": "2026-12-20T14:36:00Z", "main_valence": -1, "energy": 3, "trigger_type": "weather"},
]
EMOTIONS = [
    {"mood_id": 1, "emotion_tags": {"code": "joy"}, "intensity": 4},
    {"mood_id": 1, "emotion_tags": [{"code": "joy"}, {"code": "excited"}], "intensity": 4},
    {"mood_id": 2, "emotion_tags": {"code": "sad"}, "intensity": None},
    {"mood_id": 999, "emotion_tags": {"code": "anxious"}, "intensity": 5},
]
TRIGGERS = [
    {"mood_id": 1, "trigger_type": "people"},
    {"mood_id": 1, "trigger_type": "people"},
    {"mood_id": 1, "trigger_type": "work"},
    {"mood_id": 999, "trigger_type": "other"},
]

def build(range_key="today"):
    return build_mood_details(moods=MOODS, emotion_rows=EMOTIONS, trigger_rows=TRIGGERS, range_key=range_key)

def test_daily_checkins_preserve_order_and_exact_selection():
    records = build().daily_checkins
    assert [r.mood_id for r in records] == [1, 2]
    assert records[0].emotion_codes == ["excited", "joy"]
    assert records[1].emotion_codes == ["sad"]
    assert records[0].trigger_codes == ["people", "work"]
    assert records[1].trigger_codes == ["weather"]
    assert (records[1].main_valence, records[1].energy) == (-1, 3)

def test_daily_checkins_do_not_include_answer_or_note_text():
    records = build().model_dump()["daily_checkins"]
    assert all(set(record) == {"mood_id", "recorded_at", "main_valence", "energy", "emotion_codes", "trigger_codes"} for record in records)

def test_aggregate_missing_intensity_remains_missing():
    result = build()
    sad = next(e for e in result.emotions if e.code == "sad")
    assert sad.average_intensity is None and sad.intensity_count == 0
    assert result.within_day_change.valence_delta == -2

def test_non_daily_payload_does_not_change():
    for period in ("7d", "30d"):
        result = build(period)
        assert result.daily_checkins == []
        assert "daily_checkins" not in result.model_dump()

def test_empty_moods():
    assert build_mood_details(moods=[], emotion_rows=EMOTIONS, trigger_rows=TRIGGERS, range_key="today") is None
