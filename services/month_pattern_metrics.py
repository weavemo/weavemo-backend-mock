# services/month_pattern_metrics.py
"""Deterministic monthly observations. No inference about diagnoses or causation."""
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
from statistics import median
from services.calendar_week_report import _mean, _utc

PLEASANT = {"calm", "joy", "excited", "grateful"}
UNPLEASANT = {"anxious", "irritated", "lethargic", "sad"}


def coded_counts(points, key):
    return [{"code": code, "count": count} for code, count in
            sorted(Counter(c for p in points for c in set(p[key])).items(), key=lambda x: (-x[1], x[0]))]


def pleasant(points):
    codes = [c for p in points for c in set(p["emotionCodes"]) if c in PLEASANT | UNPLEASANT]
    return {"pleasant": sum(c in PLEASANT for c in codes), "total": len(codes)}


def rhythm(rows):
    return {"count": len(rows), "days": len({p["date"] for p in rows}),
            "mood": _mean(rows, "mainValence"), "energy": _mean(rows, "energy")}


def day_evidence(points):
    groups = defaultdict(list)
    for p in points:
        groups[p["date"]].append(p)
    return [{"date": day, "emotions": coded_counts(rows, "emotionCodes"),
             "factors": coded_counts(rows, "triggerCodes")} for day, rows in sorted(groups.items())]


def week_evidence(points, weeks):
    result = []
    for w in weeks:
        rows = [p for p in points if w["start"] <= p["date"] <= w["end"]]
        result.append({"start": w["start"], "pleasant": pleasant(rows),
                       "factors": coded_counts(rows, "triggerCodes")})
    return result


def rhythm_groups(points, zone):
    weekdays = [[] for _ in range(7)]
    periods = [[] for _ in range(4)]
    for p in points:
        local = _utc(p["recordedAt"]).astimezone(zone)
        weekdays[local.weekday()].append(p)
        hour = local.hour
        period = 0 if 5 <= hour < 12 else 1 if 12 <= hour < 17 else 2 if 17 <= hour < 22 else 3
        periods[period].append(p)
    return {"weekdays": [rhythm(rows) for rows in weekdays], "periods": [rhythm(rows) for rows in periods]}


def emotion_pairs(points):
    counts, dates, factors = Counter(), defaultdict(set), defaultdict(Counter)
    for p in points:
        for pair in combinations(sorted(set(p["emotionCodes"])), 2):
            counts[pair] += 1
            dates[pair].add(p["date"])
            factors[pair].update(set(p["triggerCodes"]))
    return [{"codes": list(pair), "count": count, "days": len(dates[pair]),
             "factors": [{"code": c, "count": n} for c, n in sorted(factors[pair].items(), key=lambda x: (-x[1], x[0]))]}
            for pair, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:12]]


def compass_bins(rows):
    return [{"valence": v, "energy": e, "count": n} for (v, e), n in
            sorted(Counter((p["mainValence"], p["energy"]) for p in rows).items())]


def halves(points):
    return {"first": compass_bins([p for p in points if int(p["date"][-2:]) <= 15]),
            "second": compass_bins([p for p in points if int(p["date"][-2:]) > 15]),
            "first_days": len({p["date"] for p in points if int(p["date"][-2:]) <= 15}),
            "second_days": len({p["date"] for p in points if int(p["date"][-2:]) > 15})}


def low_episodes(points):
    """Consecutive low check-ins form one episode within this report window.
    A later observed non-low score closes it; no inference beyond the window.
    Equal recorded times cannot establish ordering, so close only after a later timestamp.
    """
    episodes, current = [], None
    # Treat records at the same timestamp as a group; their order is unknown.
    grouped = defaultdict(list)
    for p in points:
        grouped[_utc(p["recordedAt"])].append(p)
    for t, rows in sorted(grouped.items()):
        lows = [p for p in rows if p["mainValence"] <= -1]
        if lows:
            if current is None:
                p = min(lows, key=lambda p: (p["mainValence"], p["moodId"]))
                current = {"start": t.isoformat(), "mood": p["mainValence"] + 3,
                           "end": None, "hours": None}
                episodes.append(current)
        elif current is not None:
            current["end"] = t.isoformat()
            current["hours"] = round((t - _utc(current["start"])).total_seconds() / 3600, 4)
            current = None
    closed = [p["hours"] for p in episodes if p["hours"] is not None]
    return {"low_count": sum(p["mainValence"] <= -1 for p in points),
            "episode_count": len(episodes), "closed": len(closed),
            "median_hours": round(median(closed), 4) if len(closed) >= 2 else None,
            "episodes": episodes[-31:],
            "factors": coded_counts([p for p in points if p["mainValence"] <= -1], "triggerCodes")}


def baseline(points):
    """Empirical 10th–90th percentile of daily means in the prior 3 months."""
    days = defaultdict(list)
    for p in points:
        days[p["date"]].append(p["mainValence"] + 3)
    values = sorted(sum(v) / len(v) for v in days.values())
    if len(values) < 14:
        return {"days": len(values), "mean": None, "low": None, "high": None}
    def percentile(q):
        i = (len(values) - 1) * q
        lo = int(i)
        return values[lo] + (values[min(lo + 1, len(values) - 1)] - values[lo]) * (i - lo)
    return {"days": len(values), "mean": round(sum(values) / len(values), 6),
            "low": round(percentile(.1), 6), "high": round(percentile(.9), 6)}


def variability(points):
    groups = defaultdict(list)
    for p in points:
        groups[p["date"]].append(p["mainValence"])
    vals = [(date.fromisoformat(d), sum(v) / len(v)) for d, v in sorted(groups.items())]
    swings = [abs(b - a) for (d1, a), (d2, b) in zip(vals, vals[1:]) if (d2 - d1).days == 1]
    return {"pairs": len(swings), "mean": round(sum(swings) / len(swings), 6) if len(swings) >= 3 else None}
