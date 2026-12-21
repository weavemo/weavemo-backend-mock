# services/last7_days.py
"""Evidence for the rolling seven local dates; no inferential/clinical claims."""
from datetime import date, datetime, timedelta, timezone
from collections import defaultdict
from schemas.mood import Last7DaysEvidence, Last7DaysFactor


def _rows(moods, start, end, offset):
    rows = []
    for m in moods:
        try:
            t = datetime.fromisoformat(str(m["recorded_at"]).replace("Z", "+00:00"))
            t = t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
            day = (t + timedelta(minutes=offset)).date()
            v, e = m["main_valence"], m["energy"]
            if start <= day <= end and type(v) is int and -2 <= v <= 2 and type(e) is int and 1 <= e <= 5:
                rows.append((int(m["id"]), day, v + 3, e, m.get("trigger_type")))
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    return rows


def _mean(rows, index):
    return round(sum(x[index] for x in rows) / len(rows), 4) if rows else None


def build_last7_days(moods, previous_moods, trigger_rows, end: date, offset: int, previous_loaded: bool):
    start = end - timedelta(days=6)
    current = _rows(moods, start, end, offset)
    previous = _rows(previous_moods, start - timedelta(days=7), start - timedelta(days=1), offset)
    by_id = defaultdict(set)
    ids = {x[0] for x in current}
    for row in trigger_rows:
        code = row.get("trigger_type")
        try:
            mid = int(row.get("mood_id"))
        except (TypeError, ValueError):
            continue
        if mid in ids and isinstance(code, str) and code:
            by_id[mid].add(code)
    for mid, _, _, _, legacy in current:
        if not by_id[mid] and isinstance(legacy, str) and legacy:
            by_id[mid].add(legacy)
    factors = []
    for code in sorted({code for codes in by_id.values() for code in codes}):
        yes = [r for r in current if code in by_id[r[0]]]
        no = [r for r in current if code not in by_id[r[0]]]
        factors.append(Last7DaysFactor(
            code=code, with_count=len(yes), without_count=len(no),
            with_days=len({r[1] for r in yes}), without_days=len({r[1] for r in no}),
            with_mood=_mean(yes, 2), without_mood=_mean(no, 2),
            with_min=min(r[2] for r in yes), with_max=max(r[2] for r in yes),
        ))
    return Last7DaysEvidence(
        start_date=start.isoformat(), end_date=end.isoformat(), tz_offset_min=offset,
        current_count=len(current), previous_loaded=previous_loaded,
        previous_days=len({r[1] for r in previous}), previous_count=len(previous),
        previous_mood=_mean(previous, 2), previous_energy=_mean(previous, 3),
        previous_positive_ratio=round(sum(r[2] > 3 for r in previous) / len(previous), 4) if previous else None,
        factors=sorted(factors, key=lambda f: (-f.with_count, f.code)),
    )
