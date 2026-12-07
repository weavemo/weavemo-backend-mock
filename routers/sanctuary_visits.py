# routers/sanctuary_visits.py

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, StrictBool

from db.database import get_supabase
from dependencies.auth import get_current_user

router = APIRouter()

MAX_BIGINT = 9223372036854775807


class VisitSettings(BaseModel):
    allow_friends: StrictBool


@router.get("/settings")
def get_settings(
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"

    rows = (
        db.table("sanctuary_visit_settings")
        .select("allow_friends")
        .eq("user_id", user["user_id"])
        .limit(1)
        .execute()
        .data
    )

    return {
        "allow_friends": bool(rows[0]["allow_friends"]) if rows else False
    }


@router.put("/settings")
def update_settings(
    body: VisitSettings,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    from datetime import datetime, timezone

    db.table("sanctuary_visit_settings").upsert(
        {
            "user_id": user["user_id"],
            "allow_friends": body.allow_friends,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        on_conflict="user_id",
    ).execute()

    return {"allow_friends": body.allow_friends}


@router.get("/visit/{owner_id}")
def visit_sanctuary(
    response: Response,
    owner_id: int = Path(ge=1, le=MAX_BIGINT),
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"

    result = db.rpc(
        "get_sanctuary_visit_v1",
        {
            "p_visitor": user["user_id"],
            "p_owner": owner_id,
        },
    ).execute().data

    if not isinstance(result, dict) or not result:
        raise HTTPException(
            status_code=404,
            detail="Sanctuary unavailable",
            headers={"Cache-Control": "private, no-store"},
        )

    return result
