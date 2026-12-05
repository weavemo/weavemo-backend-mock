# services/adventure_engine.py
from datetime import datetime, timedelta, timezone

REGION_DISTANCE = 18.0


def utc_now():
    return datetime.now(timezone.utc)


def parse_time(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00')) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        raise ValueError('Timestamp must include a timezone')
    return parsed.astimezone(timezone.utc)


def parse_mood_time(value):
    """Mood timestamps without an offset use the existing UTC convention."""
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00')) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def advance(distance, energy, updated_at, now):
    elapsed = max(0.0, (parse_time(now) - parse_time(updated_at)).total_seconds())
    days = int(elapsed // 86400)
    energy = min(5, max(1, int(energy)))
    return min(REGION_DISTANCE, max(0.0, float(distance)) + days * energy / 3)


def settle_daily(distance, energy, last_mood_id, cursor, now, ceiling, changes):
    cursor = parse_time(cursor)
    now = parse_time(now)
    day = timedelta(hours=24)
    distance = float(distance)

    changes = sorted(
        changes,
        key=lambda x: (parse_mood_time(x["recorded_at"]), x["id"])
    )
    index = 0

    while cursor + day <= now and distance < ceiling:
        boundary = cursor + day

        while index < len(changes):
            change = changes[index]
            if parse_mood_time(change["recorded_at"]) > boundary:
                break
            energy = change["energy"]
            last_mood_id = change["id"]
            index += 1

        distance = min(
            ceiling,
            distance + min(5, max(1, int(energy))) / 3
        )

        if ceiling - distance < 1e-9:
            distance = ceiling

        cursor = boundary

    return distance, energy, last_mood_id, cursor


def public_state(row, now):
    distance = float(row['distance'])
    return {
        'region': row['region'],
        'distance': round(distance, 6),
        'progress': round(distance / REGION_DISTANCE, 6),
        'arrived': distance >= REGION_DISTANCE,
        'startedAt': row['started_at'],
    }
