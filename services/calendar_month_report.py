# services/calendar_month_report.py
"""Private read-only calendar month aggregates. Calendar boundaries are local."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from calendar import monthrange
from services.calendar_week_report import (
    _attach, _mean, _points, _read_all, _related, _reflection_data, utc_boundary,
)

from services.month_pattern_metrics import (
    baseline, day_evidence, emotion_pairs, halves, low_episodes, pleasant, rhythm_groups,
    variability, week_evidence, coded_counts, compass_bins,
)

EARLIEST = date(1900, 1, 1)


def shift_month(start, offset):
    ordinal = start.year * 12 + start.month - 1 + offset
    year, month = divmod(ordinal, 12)
    return date(year, month + 1, 1)


def metric(rows, first, end, today):
    return {
        "start": first.isoformat(), "end": (end - timedelta(days=1)).isoformat(),
        "count": len(rows), "recorded_days": len({p["date"] for p in rows}),
        "avg_valence": _mean(rows, "mainValence"), "avg_energy": _mean(rows, "energy"),
        "partial": today < end,
    }


def _window(points, first, end):
    return [p for p in points if first.isoformat() <= p["date"] < end.isoformat()]


def _month_days(points, start, end, today):
    result = []
    for n in range((end - start).days):
        day = start + timedelta(days=n)
        rows = _window(points, day, day + timedelta(days=1))
        result.append({"date": day.isoformat(), "count": len(rows),
                       "mood": _mean(rows, "mainValence"), "energy": _mean(rows, "energy"),
                       "future": day > today})
    return result


def _weeks(points, start, end, today):
    rows = []
    first = start
    while first < end:
        stop = min(end, first + timedelta(days=7 - first.weekday()))
        rows.append(metric(_window(points, first, stop), first, stop, today))
        first = stop
    return rows


def _emotion_aggregates(points, tags):
    by_id = defaultdict(dict)
    ids = {p["moodId"] for p in points}
    for row in tags:
        mid = row.get("mood_id")
        if mid not in ids:
            continue
        intensity = row.get("intensity")
        if type(intensity) is not int or not 1 <= intensity <= 5:
            intensity = None
        joined = row.get("emotion_tags")
        for item in joined if isinstance(joined, list) else [joined]:
            if isinstance(item, dict) and isinstance(item.get("code"), str) and item["code"]:
                code = item["code"]
                if code not in by_id[mid] or by_id[mid][code] is None:
                    by_id[mid][code] = intensity
    counts = Counter()
    values = defaultdict(list)
    for selected in by_id.values():
        counts.update(selected.keys())
        for code, value in selected.items():
            if value is not None:
                values[code].append(value)
    return [{"code": code, "count": n, "intensity_count": len(values[code]),
             "avg_intensity": round(sum(values[code]) / len(values[code]), 6) if values[code] else None}
            for code, n in sorted(counts.items(), key=lambda p: (-p[1], p[0]))]


def _factors(points):
    grouped = defaultdict(list)
    for point in points:
        for code in set(point["triggerCodes"]):
            grouped[code].append(point)
    result = []
    for code, rows in grouped.items():
        other = [p for p in points if code not in p["triggerCodes"] and p["triggerCodes"]]
        co = Counter(c for p in rows for c in set(p["emotionCodes"]))
        days = len({p["date"] for p in rows})
        other_days = len({p["date"] for p in other})
        compare = len(rows) >= 5 and days >= 3 and len(other) >= 5 and other_days >= 3
        result.append({"code": code, "count": len(rows), "days": days,
                       "emotions": [{"code": c, "count": n} for c, n in sorted(co.items(), key=lambda p: (-p[1], p[0]))],
                       "comparison": {"selected": _mean(rows, "mainValence"), "other": _mean(other, "mainValence"),
                                      "other_count": len(other), "other_days": other_days} if compare else None})
    return sorted(result, key=lambda item: (-item["count"], item["code"]))


def _next_record(points):
    pairs = [(a, b) for a, b in zip(points, points[1:])
             if a["date"] == b["date"] and a["mainValence"] <= -1 and a["recordedAt"] < b["recordedAt"]]
    return {"eligible": len(pairs), "higher": sum(b["mainValence"] > a["mainValence"] for a, b in pairs),
            "same": sum(b["mainValence"] == a["mainValence"] for a, b in pairs),
            "lower": sum(b["mainValence"] < a["mainValence"] for a, b in pairs),
            "days": len({a["date"] for a, _ in pairs})}


def read_calendar_month(db, user_id, start, zone, now=None):
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(zone).date()
    if start.day != 1 or start < EARLIEST or start > today.replace(day=1):
        raise ValueError("invalid_month")
    end = shift_month(start, 1)
    first = shift_month(start, -5)
    moods = _read_all(lambda: db.table("moods").select("id,recorded_at,main_valence,energy,trigger_type")
                      .eq("user_id", user_id).gte("recorded_at", utc_boundary(first, zone).isoformat())
                      .lt("recorded_at", utc_boundary(end, zone).isoformat()).order("id"))
    all_points = _points(moods, first, end, zone, now)
    points = _window(all_points, start, end)
    previous = shift_month(start, -1)
    elapsed = min(monthrange(start.year, start.month)[1], (today - start).days + 1)
    prior_end = min(start, previous + timedelta(days=elapsed)) if today < end else start
    prior_points = _window(all_points, previous, prior_end)
    compared_points = prior_points + points
    ids = [p["moodId"] for p in points]
    related_ids = [p["moodId"] for p in compared_points]
    tags = _related(db, "mood_emotion_tags", "mood_id,tag_id,intensity,emotion_tags(code)", related_ids, ("mood_id", "tag_id"))
    triggers = _related(db, "mood_triggers", "mood_id,trigger_type", related_ids, ("mood_id", "trigger_type"))
    _attach(compared_points, moods, tags, triggers)
    bins = Counter((p["mainValence"], p["energy"]) for p in points)
    trend = []
    for index in range(-5, 1):
        begin, stop = shift_month(start, index), shift_month(start, index + 1)
        trend.append(metric(_window(all_points, begin, stop), begin, stop, today))
    comparison = metric(prior_points, previous, prior_end, today)
    weeks = _weeks(points, start, end, today)
    result = {
        "month_start": start.isoformat(), "month_end": (end - timedelta(days=1)).isoformat(),
        "local_today": today.isoformat(), "time_zone": zone.key,
        "summary": metric(points, start, end, today), "days": _month_days(points, start, end, today),
        "weeks": weeks, "trend": trend, "comparison": comparison,
        "emotions": _emotion_aggregates(points, tags), "factors": _factors(points),
        "compass": [{"valence": v, "energy": e, "count": n} for (v, e), n in sorted(bins.items())],
        "next_record": _next_record(points),
        "patterns": {
            "day_details": day_evidence(points),
            "week_details": week_evidence(points, weeks),
            "rhythms": rhythm_groups(points, zone),
            "halves": halves(points),
            "prior_compass": compass_bins(prior_points),
            "emotion_pairs": emotion_pairs(points),
            "pleasant": pleasant(points),
            "prior_pleasant": pleasant(prior_points),
            "prior_emotions": coded_counts(prior_points, "emotionCodes"),
            "prior_factors": coded_counts(prior_points, "triggerCodes"),
            "prior_factor_recorded": sum(bool(p["triggerCodes"]) for p in prior_points),
            "factor_recorded": sum(bool(p["triggerCodes"]) for p in points),
            "low": low_episodes(points),
            "prior_low": low_episodes(prior_points),
            "variation": variability(points),
            "prior_variation": variability(prior_points),
            "baseline": baseline(_window(all_points, shift_month(start, -3), start)),
        },
        "notes": None, "journal_entries": None, "reflections": None,
    }
    # Counts only; the monthly report neither fetches diary text nor returns
    # private reflection answers. The deeper text engine is a separate project.
    try:
        result["journal_entries"] = len(_read_all(lambda: db.table("journal_entries").select("id")
            .eq("user_id", user_id).eq("type", "free").gte("date", start.isoformat())
            .lt("date", min(end, today + timedelta(days=1)).isoformat()).order("id")))
    except Exception:
        pass
    try:
        # Notes are counted only for valid owned mood IDs (never return text).
        note_rows = []
        owned_ids = set(ids)
        for i in range(0, len(ids), 100):
            batch = ids[i:i + 100]
            note_rows.extend(_read_all(lambda: db.table("moods").select("id,note")
                .eq("user_id", user_id).in_("id", batch).order("id")))
        result["notes"] = len({r["id"] for r in note_rows if r.get("id") in owned_ids
                               and isinstance(r.get("note"), str) and r["note"].strip()})
    except Exception:
        pass
    try:
        result["reflections"] = _reflection_data(db, user_id, utc_boundary(start, zone),
            utc_boundary(min(end, today + timedelta(days=1)), zone), points)["totalCount"]
    except Exception:
        pass
    return result
