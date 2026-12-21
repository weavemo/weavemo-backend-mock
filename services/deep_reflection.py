# services/deep_reflection.py
from datetime import date, datetime, time, timedelta, timezone

QUESTION_KEYS_BY_SLOT = {
    1: frozenset({
        'deep_v2_1_people_1',
        'deep_v2_1_people_2',
        'deep_v2_1_work_1',
        'deep_v2_1_work_2',
        'deep_v2_1_health_1',
        'deep_v2_1_health_2',
        'deep_v2_1_money_1',
        'deep_v2_1_money_2',
        'deep_v2_1_weather_1',
        'deep_v2_1_weather_2',
        'deep_v2_1_study_1',
        'deep_v2_1_study_2',
        'deep_v2_1_sleep_1',
        'deep_v2_1_sleep_2',
        'deep_v2_1_family_1',
        'deep_v2_1_family_2',
        'deep_v2_1_exercise_1',
        'deep_v2_1_exercise_2',
        'deep_v2_1_rest_1',
        'deep_v2_1_rest_2',
        'deep_v2_1_life_change_1',
        'deep_v2_1_life_change_2',
        'deep_v2_1_other_1',
        'deep_v2_1_other_2',
        'deep_v2_1_anxious_1',
        'deep_v2_1_anxious_2',
        'deep_v2_1_irritated_1',
        'deep_v2_1_irritated_2',
        'deep_v2_1_lethargic_1',
        'deep_v2_1_lethargic_2',
        'deep_v2_1_sad_1',
        'deep_v2_1_sad_2',
        'deep_v2_1_calm_1',
        'deep_v2_1_calm_2',
        'deep_v2_1_joy_1',
        'deep_v2_1_joy_2',
        'deep_v2_1_excited_1',
        'deep_v2_1_excited_2',
        'deep_v2_1_grateful_1',
        'deep_v2_1_grateful_2',
        'deep_v2_1_stress_1',
        'deep_v2_1_stress_2',
        'deep_v2_1_gratitude_1',
        'deep_v2_1_gratitude_2',
        'deep_v2_1_habits_1',
        'deep_v2_1_habits_2',
        'deep_v2_1_negative_1',
        'deep_v2_1_negative_2',
        'deep_v2_1_positive_1',
        'deep_v2_1_positive_2',
        'deep_v2_1_neutral_1',
        'deep_v2_1_neutral_2',
    }),
    2: frozenset({
        'deep_v2_2_rest_1',
        'deep_v2_2_rest_2',
        'deep_v2_2_relationship_1',
        'deep_v2_2_relationship_2',
        'deep_v2_2_worry_1',
        'deep_v2_2_worry_2',
        'deep_v2_2_positive_1',
        'deep_v2_2_positive_2',
        'deep_v2_2_next_1',
        'deep_v2_2_next_2',
        'deep_v2_2_kindness_1',
        'deep_v2_2_kindness_2',
        'deep_v2_2_meaning_1',
        'deep_v2_2_meaning_2',
        'deep_v2_2_energy_1',
        'deep_v2_2_energy_2',
    }),
}


def validate_deep_reflections(items):
    if len(items) > 2:
        raise ValueError("invalid_deep_reflections")
    rows = []
    seen = set()
    for item in items:
        if item.slot in seen or item.questionKey not in QUESTION_KEYS_BY_SLOT.get(item.slot, ()):
            raise ValueError("invalid_deep_reflections")
        answer = item.answer.strip()
        if not 1 <= len(answer) <= 200:
            raise ValueError("invalid_deep_reflections")
        seen.add(item.slot)
        rows.append({"slot": item.slot, "question_key": item.questionKey, "answer": answer})
    return rows


def reflection_window(scope, week_start, offset, now=None):
    if not -840 <= offset <= 840:
        raise ValueError("invalid_reflection_period")
    now = now or datetime.now(timezone.utc)
    local_today = (now + timedelta(minutes=offset)).date()
    if scope == "today" and week_start is None:
        start, days = local_today, 1
    elif scope == "week" and isinstance(week_start, date) and week_start.weekday() == 0:
        start, days = week_start, 7
    else:
        raise ValueError("invalid_reflection_period")
    utc_start = datetime.combine(start, time.min) - timedelta(minutes=offset)
    return utc_start.isoformat(), (utc_start + timedelta(days=days)).isoformat()
