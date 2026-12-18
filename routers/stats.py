# routers/stats.py

from fastapi import APIRouter, Depends, Query, HTTPException
from datetime import date, datetime, timezone

from dependencies.auth import get_current_user
from db.database import get_supabase

router = APIRouter()

def _get_or_create_user_stats(supabase, user_id: int):
    try:
        res = supabase.table("user_stats").select("*").eq("user_id", user_id).execute()
    except Exception:
        # 🔥 fallback (절대 터지지 않게)
        return {
            "user_id": user_id,
            "xp": 0,
            "level": 1,
            "daily_xp": 0,
            "daily_xp_date": None,
            "streak_days": 0,
            "plan": "free",
        }
    if not res.data:
        supabase.table("user_stats").insert({
            "user_id": user_id,
            "xp": 0,
            "level": 1,
            "daily_xp": 0,
            "daily_xp_date": None,
            "streak_days": 0,
            "plan": "free",
        }).execute()
        res = supabase.table("user_stats").select("*").eq("user_id", user_id).execute()
    return (res.data or [])[0]

def _rpc_object(supabase, name: str, user_id: int):
    """Return only a valid service-role RPC object; never fabricate point data."""
    try:
        result = supabase.rpc(name, {"p_user_id": user_id}).execute().data
    except Exception as error:
        raise HTTPException(status_code=503, detail="Reward service unavailable") from error
    if not isinstance(result, dict):
        raise HTTPException(status_code=503, detail="Invalid reward service response")
    return result


def _valid_iso_date(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _utc_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Timestamp must be a string")
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("Timestamp timezone missing")
    return instant.astimezone(timezone.utc)


def _daily_status(supabase, user_id: int):
    status = _rpc_object(supabase, "get_daily_activity_point_status_v1", user_id)
    try:
        fields = ("daily_points", "daily_point_cap", "daily_xp_cap", "remaining_points")
        if any(type(status[key]) is not int or status[key] < 0 for key in fields):
            raise ValueError("Invalid point total")
        if status["remaining_points"] != max(0, status["daily_point_cap"] - status["daily_points"]):
            raise ValueError("Inconsistent remaining points")
        if not _valid_iso_date(status["local_date"]):
            raise ValueError("Invalid account date")
        if not isinstance(status["timezone"], str) or not status["timezone"].strip():
            raise ValueError("Invalid account timezone")
        start = _utc_timestamp(status["start_at"])
        end = _utc_timestamp(status["end_at"])
        if start >= end:
            raise ValueError("Invalid day range")
    except (KeyError, ValueError, TypeError, OverflowError) as error:
        raise HTTPException(status_code=503, detail="Invalid reward service response") from error
    return status, start.isoformat(), end.isoformat()


@router.get("/profile")
def get_stats_profile(
    tz_offset_min: int = Query(0, ge=-840, le=840),
    current_user=Depends(get_current_user),
):
    # The offset remains a backward-compatible query argument. The DB supplies
    # the verified account calendar, actual positive grants, and current cap.
    supabase = get_supabase()
    user_id = current_user["user_id"]
    row = _get_or_create_user_stats(supabase, user_id)
    status, _, _ = _daily_status(supabase, user_id)
    daily_xp = row["daily_xp"] if row["daily_xp_date"] == status["local_date"] else 0
    return {
        "level": row["level"],
        "xp": row["xp"],
        "streak_days": row["streak_days"],
        "daily_xp": daily_xp,
        "daily_points": status["daily_points"],
        "daily_xp_cap": status["daily_xp_cap"],
        "daily_point_cap": status["daily_point_cap"],
        "daily_points_remaining": status["remaining_points"],
        "point_local_date": status["local_date"],
        "point_timezone": status["timezone"],
        "plan": row.get("plan", "free"),
    }


@router.post("/daily-checkin")
def daily_checkin(
    tz_offset_min: int = Query(0, ge=-840, le=840),
    current_user=Depends(get_current_user),
):
    supabase = get_supabase()
    result = _rpc_object(supabase, "complete_daily_checkin_v1", current_user["user_id"])
    reward = result.get("reward")
    if (
        result.get("ok") is not True
        or not _valid_iso_date(result.get("date"))
        or not isinstance(reward, dict)
        or type(reward.get("points_gained")) is not int
        or reward["points_gained"] < 0
        or type(reward.get("point_balance")) is not int
        or reward["point_balance"] < 0
        or not isinstance(reward.get("reason"), str)
    ):
        raise HTTPException(status_code=503, detail="Invalid reward service response")
    return result


@router.get("/actions/completed/today")
def get_completed_actions_today(
    tz_offset_min: int = Query(0, ge=-840, le=840),
    current_user=Depends(get_current_user),
):
    supabase = get_supabase()
    user_id = current_user.get("user_id") or current_user.get("id")
    _, start, end = _daily_status(supabase, user_id)
    try:
        res = (
            supabase.table("action_logs")
            .select("action_id")
            .eq("user_id", user_id)
            .gte("completed_at", start)
            .lt("completed_at", end)
            .execute()
        )
    except Exception as error:
        raise HTTPException(status_code=503, detail="Completed actions unavailable") from error
    return {"actions": [r["action_id"] for r in (res.data or [])]}


@router.post("/xp/increment")
def increment_xp(
    amount: int = Query(None, gt=0),
    source: str = Query(None),
    action_id: int | None = Query(None),
    tz_offset_min: int = Query(0, ge=-840, le=840),
    current_user=Depends(get_current_user),
):
    if amount is None or source is None:
        raise HTTPException(
            status_code=400,
            detail="amount and source are required",
        )

    source = source.strip().lower()

    if source == "journals":
        source = "journal"

    # Legacy request hints; the DB decides actual XP from operating settings.
    expected_amounts = {
        "mood": 20,
        "journal": 20,
        "action": 15,
    }

    if source not in expected_amounts:
        raise HTTPException(
            status_code=400,
            detail="Invalid XP source",
        )

    if amount != expected_amounts[source]:
        raise HTTPException(
            status_code=400,
            detail="Invalid XP amount",
        )

    if source == "action" and (
        action_id is None or action_id <= 0
    ):
        raise HTTPException(
            status_code=400,
            detail="action_id is required",
        )

    supabase = get_supabase()

    result = supabase.rpc(
        "grant_activity_xp",
        {
            "p_user_id": current_user["user_id"],
            "p_source": source,
            "p_action_id": action_id,
            "p_tz_offset_min": tz_offset_min,
        },
    ).execute()

    return result.data

@router.post("/actions/feedback")
def save_action_feedback(
    action_id: int = Query(None),
    feedback: int = Query(None),  # -1 | 0 | 1
    current_user=Depends(get_current_user),
):
    if action_id is None or feedback is None:
        raise ValueError("action_id and feedback are required")
    
    supabase = get_supabase()
    user_id = current_user["user_id"]

    supabase.table("action_logs").update({
        "feedback": feedback,
    }).eq("user_id", user_id).eq("action_id", action_id).is_("feedback", None).execute()

    return {"ok": True}


