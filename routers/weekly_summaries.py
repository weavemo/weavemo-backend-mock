# routers/weekly_summaries.py
from fastapi import APIRouter, Depends, Query

from dependencies.auth import get_current_user
from dependencies.premium import feature_allowed
from db.database import get_supabase
from services.weekly_summary_service import build_weekly_summary
from postgrest.exceptions import APIError

router = APIRouter()


def _visible_weekly_summary(row: dict, is_premium: bool) -> dict:
    if is_premium:
        return row

    # Whitelist basic fields so newly added premium fields are not exposed.
    basic_fields = (
        "week_start", "week_end", "avg_valence", "avg_energy",
        "mood_checks", "journal_days", "points_gained", "points_possible",
    )
    result = {key: row[key] for key in basic_fields if key in row}
    pattern = row.get("weekday_pattern")
    if isinstance(pattern, list):
        result["weekday_pattern"] = [
            {key: item[key] for key in ("day", "valence", "energy") if key in item}
            for item in pattern if isinstance(item, dict)
        ]
    else:
        result["weekday_pattern"] = None
    emotions = row.get("top_emotions")
    result["top_emotions"] = [
        {key: item[key] for key in ("code", "count") if key in item}
        for item in emotions if isinstance(item, dict)
    ] if isinstance(emotions, list) else []
    return result


@router.get("/weekly-summaries")
def get_weekly_summary(
    week_start: str = Query(None),
    current_user=Depends(get_current_user),
):
    if week_start is None:
        raise ValueError("Week_start is required")
    supabase = get_supabase()
    user_id = current_user["user_id"]
    is_premium = feature_allowed(supabase, user_id, "weekly_detail")

    res = (
        supabase.table("weekly_summaries")
        .select("*")
        .eq("user_id", user_id)
        .eq("week_start", week_start)
        .limit(1)
        .execute()
    )

    rows = res.data or []
    if rows:
        row = rows[0]
        is_empty = (
            row.get("weekday_pattern") is None
            and row.get("summary_text") is None
            and (row.get("mood_checks") in [None, 0])
        )
        if not is_empty:
            return _visible_weekly_summary(row, is_premium)
        payload = build_weekly_summary(
            supabase=supabase,
            user_id=user_id,
            week_start=week_start,
        )
        supabase.table("weekly_summaries").upsert(payload, on_conflict="user_id,week_start").execute()
        res2 = supabase.table("weekly_summaries").select("*").eq("id", row["id"]).limit(1).execute()
        return _visible_weekly_summary((res2.data or [payload])[0], is_premium)

    payload = build_weekly_summary(
        supabase=supabase,
        user_id=user_id,
        week_start=week_start,
    )

    try:
        supabase.table("weekly_summaries").upsert(payload, on_conflict="user_id,week_start").execute()
    except APIError as e:
        if getattr(e, "args", None) and isinstance(e.args[0], dict) and e.args[0].get("code") == "23505":
            pass
        else:
            raise
    res2 = (
        supabase.table("weekly_summaries")
        .select("*")
        .eq("user_id", user_id)
        .eq("week_start", week_start)
        .limit(1)
        .execute()
    )
    return _visible_weekly_summary((res2.data or [payload])[0], is_premium)

# Individual mood records for a selected weekly report.
@router.get("/weekly-summaries/mood-points")
def get_weekly_mood_points(
    week_start: str = Query(...),
    current_user=Depends(get_current_user),
):
    from datetime import date, datetime, time, timedelta
    from fastapi import HTTPException

    if not feature_allowed(get_supabase(), current_user["user_id"], "weekly_detail"):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "SUBSCRIPTION_REQUIRED",
                "feature": "weekly_mood_points",
            },
        )

    try:
        start_date = date.fromisoformat(week_start)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid week_start")

    if start_date.weekday() != 0:
        raise HTTPException(
            status_code=422,
            detail="week_start must be Monday",
        )

    # Match the existing weekly summary's UTC boundaries.
    start = datetime.combine(start_date, time.min)
    end = start + timedelta(days=7)

    supabase = get_supabase()
    user_id = current_user["user_id"]

    response = (
        supabase.table("moods")
        .select("date, recorded_at, main_valence, energy")
        .eq("user_id", user_id)
        .gte("recorded_at", start.isoformat())
        .lt("recorded_at", end.isoformat())
        .order("recorded_at", desc=False)
        .execute()
    )

    return {
        "week_start": week_start,
        "points": [
            {
                "date": row.get("date"),
                "recordedAt": row.get("recorded_at"),
                "mainValence": row.get("main_valence"),
                "energy": row.get("energy"),
            }
            for row in (response.data or [])
        ],
    }


# W11: a fresh, private calendar report. The legacy summary and points APIs
# remain unchanged for callers that depend on their existing contract.
from datetime import date as CalendarDate
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from services.calendar_week_report import read_calendar_week


@router.get("/weekly-summaries/report")
def get_calendar_week_report(
    week_start: CalendarDate = Query(...),
    time_zone: str = Query(..., min_length=1, max_length=100),
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    try:
        zone = ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Invalid time zone") from None
    user_id = current_user["user_id"]
    premium = feature_allowed(supabase, user_id, "weekly_detail")
    try:
        report = read_calendar_week(supabase, user_id, week_start, zone, premium)
    except ValueError as exc:
        if str(exc) == "invalid_week":
            raise HTTPException(422, "Invalid calendar week") from None
        raise HTTPException(503, "Could not load calendar report") from None
    except Exception:
        # No private answers or data payloads in error logs.
        raise HTTPException(503, "Could not load calendar report") from None
    return JSONResponse(report, headers={"Cache-Control": "private, no-store"})
