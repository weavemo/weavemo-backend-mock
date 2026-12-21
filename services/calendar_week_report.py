# services/calendar_week_report.py
"""Read-only, account-scoped calendar-week evidence; no cached summary writes."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

PAGE = 500
MAX_ROWS = 20000


def local_week(today):
    return today - timedelta(days=today.weekday())


def utc_boundary(day, zone):
    return datetime.combine(day, time.min, tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)


def _utc(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def _read_all(factory):
    rows = []
    while True:
        page = factory().range(len(rows), len(rows) + PAGE - 1).execute().data
        if not isinstance(page, list):
            raise ValueError("invalid_rows")
        rows.extend(page)
        if len(rows) > MAX_ROWS:
            raise ValueError("report_row_limit")
        if len(page) < PAGE:
            return rows


def _mean(rows, key):
    return round(sum(row[key] for row in rows) / len(rows), 6) if rows else None


def _points(rows, first, last, zone, now):
    points = {}
    for row in rows:
        try:
            stamp = _utc(row["recorded_at"])
            day = stamp.astimezone(zone).date()
            v, e = row["main_valence"], row["energy"]
            mid = int(row["id"])
            if mid <= 0 or not first <= day < last or stamp > now:
                continue
            if type(v) is not int or not -2 <= v <= 2 or type(e) is not int or not 1 <= e <= 5:
                continue
            points[mid] = {"moodId": mid, "recordedAt": stamp.isoformat(), "date": day.isoformat(),
                           "mainValence": v, "energy": e, "emotionCodes": [], "triggerCodes": []}
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    return sorted(points.values(), key=lambda p: (p["recordedAt"], p["moodId"]))


def _summary(points, start, today):
    days = []
    for index in range(7):
        day = start + timedelta(days=index)
        rows = [p for p in points if p["date"] == day.isoformat()]
        days.append({"date": day.isoformat(), "count": len(rows), "mood": _mean(rows, "mainValence"),
                     "energy": _mean(rows, "energy"), "future": day > today})
    return {"week_start": start.isoformat(), "recorded_days": sum(d["count"] > 0 for d in days),
            "count": len(points), "avg_valence": _mean(points, "mainValence"),
            "avg_energy": _mean(points, "energy"), "days": days, "partial": start + timedelta(days=6) >= today}


def _related(db, table, columns, ids, order):
    out = []
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]
        def query():
            q = db.table(table).select(columns).in_("mood_id", batch)
            for key in order:
                q = q.order(key)
            return q
        out.extend(_read_all(query))
    return out


def _attach(points, moods, emotion_rows, trigger_rows):
    ids = {p["moodId"] for p in points}
    emotion = defaultdict(set)
    triggers = defaultdict(set)
    for row in emotion_rows:
        mid = row.get("mood_id")
        if mid not in ids:
            continue
        joined = row.get("emotion_tags")
        for item in joined if isinstance(joined, list) else [joined]:
            if isinstance(item, dict) and isinstance(item.get("code"), str) and item["code"]:
                emotion[mid].add(item["code"])
    for row in trigger_rows:
        mid, code = row.get("mood_id"), row.get("trigger_type")
        if mid in ids and isinstance(code, str) and code:
            triggers[mid].add(code)
    for row in moods:
        mid, code = row.get("id"), row.get("trigger_type")
        if mid in ids and not triggers[mid] and isinstance(code, str) and code:
            triggers[mid].add(code)
    for p in points:
        p["emotionCodes"] = sorted(emotion[p["moodId"]])
        p["triggerCodes"] = sorted(triggers[p["moodId"]])


def _reflection_data(db, user_id, start, end, points):
    # The existing private RPC accepts at most 168h. A DST-fall week may be 169h.
    # Split only when necessary; both subranges are half-open and disjoint.
    ids = {p["moodId"] for p in points}
    total = 0
    items = []
    while start < end:
        stop = min(end, start + timedelta(days=7))
        data = db.rpc("d46_read_mood_reflections_v1", {
            "p_user_id": user_id, "p_start_utc": start.isoformat(), "p_end_utc": stop.isoformat()
        }).execute().data
        if not isinstance(data, dict) or type(data.get("totalCount")) is not int or not isinstance(data.get("items"), list):
            raise ValueError("invalid_reflections")
        if data["totalCount"] < len(data["items"]):
            raise ValueError("invalid_reflection_count")
        total += data["totalCount"]
        # Keep only authenticated owner's selected mood IDs and explicitly allowed fields.
        for answer in data["items"]:
            if answer.get("moodId") not in ids or not isinstance(answer.get("answer"), str):
                continue
            items.append({k: answer[k] for k in ("moodId", "slot", "questionKey", "questionVersion", "answer", "recordedAt")})
        start = stop
    items.sort(key=lambda r: (_utc(r["recordedAt"]), r["moodId"]), reverse=True)
    return {"totalCount": total, "items": items[:200]}


def read_calendar_week(db, user_id, start, zone, premium, now=None):
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(zone).date()
    if start.weekday() != 0 or start < date(1900, 1, 1) or start > local_week(today):
        raise ValueError("invalid_week")
    first = start - timedelta(days=21) if premium else start
    end = start + timedelta(days=7)
    start_utc, end_utc = utc_boundary(start, zone), utc_boundary(end, zone)
    moods = _read_all(lambda: db.table("moods").select("id,recorded_at,main_valence,energy,trigger_type")
                          .eq("user_id", user_id).gte("recorded_at", utc_boundary(first, zone).isoformat())
                          .lt("recorded_at", end_utc.isoformat()).order("id"))
    all_points = _points(moods, first, end, zone, now)
    current = [p for p in all_points if p["date"] >= start.isoformat()]
    ids = [p["moodId"] for p in current]
    emotions = _related(db, "mood_emotion_tags", "mood_id,tag_id,emotion_tags(code)", ids, ("mood_id", "tag_id"))
    triggers = _related(db, "mood_triggers", "mood_id,trigger_type", ids, ("mood_id", "trigger_type")) if premium else []
    _attach(current, moods if premium else [], emotions, triggers)
    tally = Counter(code for p in current for code in p["emotionCodes"])
    summary = _summary(current, start, today)
    result = {"week_start": start.isoformat(), "week_end": (end - timedelta(days=1)).isoformat(),
              "local_today": today.isoformat(), "time_zone": zone.key, "premium": premium,
              "summary": summary, "emotions": [{"code": c, "count": n} for c,n in sorted(tally.items(), key=lambda x: (-x[1],x[0]))],
              "journal_entries": None, "reflections": None, "weekly_reflection": None, "weekly_reflection_loaded": False}
    # Auxiliary sources may fail independently. Unknown is not zero.
    try:
        records = _read_all(lambda: db.table("journal_entries").select("id").eq("user_id", user_id)
                            .eq("type", "free").gte("date", start.isoformat()).lt("date", end.isoformat()).order("id"))
        result["journal_entries"] = len(records)
    except Exception:
        pass
    try:
        result["reflections"] = _reflection_data(db, user_id, start_utc, end_utc, current)
    except Exception:
        pass
    try:
        data = (db.table("journal_entries").select("content").eq("user_id", user_id)
                .eq("type", "reflection").eq("date", start.isoformat()).order("id", desc=True).limit(1).execute().data)
        if not isinstance(data, list):
            raise ValueError("invalid_weekly_reflection")
        result["weekly_reflection"] = {"content": data[0]["content"]} if data else None
        result["weekly_reflection_loaded"] = True
    except Exception:
        pass
    if premium:
        trend = []
        for index in range(4):
            week = first + timedelta(days=index * 7)
            stop = week + timedelta(days=7)
            rows = [p for p in all_points if week.isoformat() <= p["date"] < stop.isoformat()]
            item = _summary(rows, week, today)
            trend.append({k: item[k] for k in ("week_start", "recorded_days", "count", "avg_valence", "avg_energy", "partial")})
        result["detail"] = {"points": current, "trend": trend}
    return result
