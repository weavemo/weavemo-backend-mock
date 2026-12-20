# routers/product_analytics.py
"""Minimal UI observations and admin-only aggregate product metrics."""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from db.database import get_supabase
from dependencies.auth import get_current_user
from dependencies.admin import require_admin

router = APIRouter(tags=["Product analytics"])
logger = logging.getLogger(__name__)
HEADERS = {"Cache-Control": "private, no-store"}
UIEvent = Literal["return", "world", "egg_tapped", "egg_cracked"]
EventName = Literal[
    "signup", "mood", "world", "post", "friend", "return",
    "egg_created", "egg_tapped", "egg_cracked", "egg_hatched",
    "companion_cared", "item_purchased", "mystery_claimed"
]
EVENTS = frozenset((
    "signup", "mood", "world", "post", "friend", "return",
    "egg_created", "egg_tapped", "egg_cracked", "egg_hatched",
    "companion_cared", "item_purchased", "mystery_claimed"
))
Count = Annotated[int, Field(strict=True, ge=0)]
Day = Annotated[str, Field(strict=True, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UIEventInput(ClosedModel):
    event: UIEvent


class UIEventResult(ClosedModel):
    ok: Literal[True]
    recorded: StrictBool


class EventCount(ClosedModel):
    events: Count
    users: Count


class DailyMetrics(ClosedModel):
    day: Day
    dau: Count
    events: dict[EventName, EventCount]


class SignupCohort(ClosedModel):
    signed_up: Count
    mood_users: Count
    world_users: Count
    post_users: Count
    friend_users: Count
    returned_later_users: Count


class EggFunnel(ClosedModel):
    created: Count
    hatched: Count
    cared: Count


class MetricsResult(ClosedModel):
    ok: Literal[True]
    start_day: Day
    end_day: Day
    timezone: Literal["UTC"]
    active_users: Count
    days: list[DailyMetrics] = Field(min_length=1, max_length=31)
    totals: dict[EventName, EventCount]
    signup_cohort: SignupCohort
    egg_funnel: EggFunnel


def _actor(user):
    raw = user.get("user_id") if isinstance(user, dict) else None
    if type(raw) is not int or not 1 <= raw <= 9223372036854775807:
        raise HTTPException(401, "Invalid identity", headers=HEADERS)
    return raw


def _unavailable():
    # Never log the database error body, request body, JWT, or identifiers.
    logger.warning("Product analytics unavailable")
    return HTTPException(503, "Analytics unavailable", headers=HEADERS)


def _validate_counts(counts):
    if set(counts) != EVENTS or any(x.users > x.events for x in counts.values()):
        raise ValueError("Invalid metric count projection")


def _check_metrics(result, start, end):
    if result.ok is not True or result.start_day != start.isoformat() or result.end_day != end.isoformat():
        raise ValueError("Invalid metric range")
    expected_days = [
        (start + timedelta(days=n)).isoformat()
        for n in range((end - start).days + 1)
    ]
    if [entry.day for entry in result.days] != expected_days:
        raise ValueError("Invalid daily metric sequence")
    _validate_counts(result.totals)
    for entry in result.days:
        _validate_counts(entry.events)
        if entry.dau != entry.events["return"].users:
            raise ValueError("Invalid daily active count")
    for name in EVENTS:
        if sum(day.events[name].events for day in result.days) != result.totals[name].events:
            raise ValueError("Invalid period count")
    if result.active_users != result.totals["return"].users:
        raise ValueError("Invalid active count")
    cohort = result.signup_cohort
    if any(x > cohort.signed_up for x in (
        cohort.mood_users, cohort.world_users, cohort.post_users,
        cohort.friend_users, cohort.returned_later_users
    )):
        raise ValueError("Invalid signup cohort")
    funnel = result.egg_funnel
    if not 0 <= funnel.cared <= funnel.hatched <= funnel.created:
        raise ValueError("Invalid egg funnel")


@router.post("/analytics/events", response_model=UIEventResult)
def record_ui_event(body: UIEventInput, response: Response,
                    db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    uid = _actor(user)
    try:
        result = db.rpc("d43_record_ui_event_v1", {
            "p_user_id": uid,
            "p_event_name": body.event,
        }).execute().data
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("Invalid event acknowledgment")
        return UIEventResult.model_validate(result)
    except Exception:
        raise _unavailable() from None


@router.get("/admin/analytics/metrics", response_model=MetricsResult)
def metrics(response: Response, start_day: date | None = Query(default=None),
            end_day: date | None = Query(default=None),
            db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    _actor(user)
    today = datetime.now(timezone.utc).date()
    end = end_day or today
    earliest = today - timedelta(days=89)
    if end > today or end < earliest:
        raise HTTPException(422, "Invalid analytics range", headers=HEADERS)
    start = start_day or max(earliest, end - timedelta(days=6))
    if start > end or start < earliest or (end - start).days > 30:
        raise HTTPException(422, "Invalid analytics range", headers=HEADERS)
    try:
        data = db.rpc("d43_admin_metrics_v1", {
            "p_start_day": start.isoformat(),
            "p_end_day": end.isoformat(),
        }).execute().data
        if not isinstance(data, dict) or data.get("ok") is not True:
            raise ValueError("Invalid metric response")
        result = MetricsResult.model_validate(data)
        _check_metrics(result, start, end)
        return result
    except Exception:
        raise _unavailable() from None
